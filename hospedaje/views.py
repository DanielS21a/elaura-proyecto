from django.conf import settings
from datetime import datetime

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import DetailView

from habitaciones.models import Habitacion
from pagos.forms import PagoForm
from pagos.models import Pago
from usuarios.mixins import PersonalRequeridoMixin

from .forms import SolicitudHospedajeForm
from .models import Hospedaje
from .services import (
    buscar_pasajero_por_rut,
    calcular_costo,
    concretar_hospedaje,
    confirmar_pago_webpay,
    finalizar_hospedaje,
    iniciar_pago_webpay,
    normalizar_y_validar_rut,
    proponer_habitaciones,
    validar_solicitud,
)

# Clave de sesión con la solicitud validada que espera el pago. No se guarda en la base:
# el hospedaje solo existe una vez pagado (RN08, RN09).
SESION_SOLICITUD = 'hospedaje_en_curso'


def formatear_clp(monto):
    return f'${monto:,}'.replace(',', '.') + ' CLP'


class BuscarPasajeroRutView(PersonalRequeridoMixin, View):
    """RN06: busca un pasajero por RUT para reutilizar sus datos al registrar un hospedaje."""

    def get(self, request):
        rut = request.GET.get('rut', '').strip()
        if not rut:
            return JsonResponse({'encontrado': False})
        try:
            pasajero = buscar_pasajero_por_rut(rut)
        except ValidationError as exc:
            return JsonResponse({'encontrado': False, 'error': exc.messages[0]}, status=400)

        if pasajero is None:
            # Se devuelve el RUT normalizado para mostrarlo con el formato correcto.
            return JsonResponse({'encontrado': False, 'rut': normalizar_y_validar_rut(rut)})

        hospedajes = Hospedaje.objects.filter(detalles__pasajeros=pasajero, eliminada=False).distinct()
        activo = hospedajes.filter(estado=Hospedaje.Estado.ACTIVA).first()
        return JsonResponse({
            'encontrado': True,
            'rut': pasajero.rut,
            'nombre': pasajero.nombre,
            'telefono': pasajero.telefono,
            'correo': pasajero.correo,
            'estadias': hospedajes.count(),
            'hospedaje_activo': activo.pk if activo else None,
        })


class RegistrarHospedajeView(PersonalRequeridoMixin, View):
    """Pasos 1 y 2 del registro: cantidad y días, luego pasajeros, habitaciones y responsable."""

    template_name = 'hospedaje/registrar.html'

    def _habitaciones_vacantes(self):
        return list(
            Habitacion.objects.filter(
                eliminada=False,
                estado=Habitacion.Disponibilidad.VACANTE,
            ).order_by('-capacidad', 'numero')
        )

    def _fila(self, indice, rut='', nombre='', telefono='', correo='', habitacion_id=''):
        return {
            'indice': indice,
            'numero': indice + 1,
            'rut': rut,
            'nombre': nombre,
            'telefono': telefono,
            'correo': correo,
            'habitacion_id': habitacion_id,
        }

    def _construir_filas_iniciales(self, cantidad_pasajeros, propuesta):
        asignaciones_iniciales = []
        for habitacion in propuesta:
            for _ in range(habitacion.capacidad):
                asignaciones_iniciales.append(habitacion.id)

        return [
            self._fila(i, habitacion_id=asignaciones_iniciales[i] if i < len(asignaciones_iniciales) else '')
            for i in range(cantidad_pasajeros)
        ]

    def _contexto_paso_2(self, cantidad, dias, filas, responsable_indice, ids_propuestas, error=None):
        return {
            'paso': 2,
            'error': error,
            'cantidad_pasajeros': cantidad,
            'dias_estadia': dias,
            'costo_estimado': formatear_clp(calcular_costo(cantidad, dias)),
            'habitaciones_vacantes': self._habitaciones_vacantes(),
            'ids_propuestas': ids_propuestas,
            'filas_pasajeros': filas,
            'responsable_indice': responsable_indice,
        }

    def get(self, request):
        solicitud = request.session.get(SESION_SOLICITUD)

        # Volver desde la pantalla de pago para corregir datos: se reconstruye el paso 2.
        if request.GET.get('editar') and solicitud:
            filas = []
            responsable_indice = 0
            for asignacion in solicitud['asignaciones']:
                for datos in asignacion['pasajeros']:
                    if datos['rut'] == solicitud['rut_responsable']:
                        responsable_indice = len(filas)
                    filas.append(self._fila(len(filas), habitacion_id=asignacion['habitacion_id'], **datos))
            ids = [a['habitacion_id'] for a in solicitud['asignaciones']]
            return render(request, self.template_name, self._contexto_paso_2(
                len(filas), solicitud['dias_estadia'], filas, responsable_indice, ids,
            ))

        return render(request, self.template_name, {'paso': 1, 'form': SolicitudHospedajeForm()})

    def post(self, request):
        paso = request.POST.get('paso', '1')

        # Paso 1: validar cantidad de pasajeros y días, proponer habitaciones y calcular costo.
        if paso == '1':
            form = SolicitudHospedajeForm(request.POST)
            if not form.is_valid():
                return render(request, self.template_name, {'paso': 1, 'form': form})

            cantidad = form.cleaned_data['cantidad_pasajeros']
            dias = form.cleaned_data['dias_estadia']
            propuesta = proponer_habitaciones(cantidad)

            if not propuesta:
                messages.error(
                    request,
                    f'No hay suficiente capacidad en habitaciones vacantes para {cantidad} pasajero(s).',
                )
                return render(request, self.template_name, {'paso': 1, 'form': form})

            return render(request, self.template_name, self._contexto_paso_2(
                cantidad, dias,
                self._construir_filas_iniciales(cantidad, propuesta),
                0,
                [h.id for h in propuesta],
            ))

        # Paso 2: validar pasajeros, habitaciones y responsable. No se guarda nada todavía:
        # la solicitud pasa a la pantalla de pago y solo se registra si el cliente paga.
        form = SolicitudHospedajeForm(request.POST)
        if not form.is_valid():
            messages.error(request, 'La solicitud no es válida. Vuelve a ingresar los datos.')
            return redirect('hospedaje:registrar')
        cantidad = form.cleaned_data['cantidad_pasajeros']
        dias = form.cleaned_data['dias_estadia']
        responsable_raw = request.POST.get('responsable', '')
        responsable_indice = int(responsable_raw) if responsable_raw.isdigit() else -1

        filas = []
        asignaciones_por_hab = {}
        rut_responsable = ''
        error = None

        for i in range(cantidad):
            hab_raw = request.POST.get(f'habitacion_{i}', '')
            datos = {
                'rut': request.POST.get(f'rut_{i}', '').strip(),
                'nombre': request.POST.get(f'nombre_{i}', '').strip(),
                'telefono': request.POST.get(f'telefono_{i}', '').strip(),
                'correo': request.POST.get(f'correo_{i}', '').strip(),
            }
            hab_id = int(hab_raw) if hab_raw.isdigit() else ''
            filas.append(self._fila(i, habitacion_id=hab_id, **datos))

            if i == responsable_indice:
                rut_responsable = datos['rut']

            if hab_id:
                asignaciones_por_hab.setdefault(hab_id, []).append(datos)
            else:
                error = 'Todos los pasajeros deben tener una habitación seleccionada.'

        if not rut_responsable and not error:
            error = 'Debes elegir al pasajero responsable.'

        if not error:
            asignaciones = [
                {'habitacion_id': h_id, 'pasajeros': pasajeros}
                for h_id, pasajeros in asignaciones_por_hab.items()
            ]
            try:
                asignaciones, rut_responsable = validar_solicitud(dias, asignaciones, rut_responsable)
            except ValidationError as exc:
                error = ' '.join(exc.messages)
            else:
                request.session[SESION_SOLICITUD] = {
                    'dias_estadia': dias,
                    'asignaciones': asignaciones,
                    'rut_responsable': rut_responsable,
                }
                return redirect('hospedaje:pago')

        return render(request, self.template_name, self._contexto_paso_2(
            cantidad, dias, filas, max(responsable_indice, 0), list(asignaciones_por_hab.keys()), error,
        ))


def consentimientos_generados(solicitud):
    """Fecha en que se generaron los consentimientos de la solicitud en curso, o None."""
    generados = solicitud.get('consentimientos_generados')
    return datetime.fromisoformat(generados) if generados else None


class ConsentimientosSolicitudView(PersonalRequeridoMixin, View):
    """RN13: genera el documento imprimible de consentimiento de cada pasajero ANTES del pago.

    Se arma con los datos de la solicitud en curso (aún no hay nada guardado). Al generarlo se
    marca la solicitud, porque el pago no se puede registrar sin este paso.
    """

    def get(self, request):
        solicitud = request.session.get(SESION_SOLICITUD)
        if not solicitud:
            messages.warning(request, 'No hay un hospedaje en curso. Comienza un nuevo registro.')
            return redirect('hospedaje:registrar')

        ahora = timezone.now()
        solicitud['consentimientos_generados'] = ahora.isoformat()
        request.session.modified = True

        habitaciones = Habitacion.objects.in_bulk([a['habitacion_id'] for a in solicitud['asignaciones']])
        todos = [datos for a in solicitud['asignaciones'] for datos in a['pasajeros']]
        responsable = next(p for p in todos if p['rut'] == solicitud['rut_responsable'])
        documentos = [
            {
                **datos,
                'habitacion': habitaciones[asignacion['habitacion_id']].numero,
                'es_responsable': datos['rut'] == solicitud['rut_responsable'],
                'folio': None,
                'fecha': ahora,
            }
            for asignacion in solicitud['asignaciones']
            for datos in asignacion['pasajeros']
        ]
        return render(request, 'consentimiento/imprimible.html', {
            'documentos': documentos,
            'dias_estadia': solicitud['dias_estadia'],
            'responsable': responsable['nombre'],
            'url_volver': reverse('hospedaje:pago'),
            'texto_volver': 'Volver al pago',
        })


class ConsentimientosHospedajeView(PersonalRequeridoMixin, View):
    """Reimprime los consentimientos de un hospedaje ya pagado, con su número de documento."""

    def get(self, request, pk):
        hospedaje = get_object_or_404(
            Hospedaje.objects.select_related('responsable__pasajero')
            .prefetch_related('detalles__habitacion', 'detalles__pasajeros__documento'),
            pk=pk,
        )
        if hospedaje.pago_id is None:
            raise Http404('El hospedaje no tiene consentimientos generados.')

        documentos = []
        for detalle in hospedaje.detalles.all():
            for pasajero in detalle.pasajeros.all():
                documentos.append({
                    'rut': pasajero.rut,
                    'nombre': pasajero.nombre,
                    'telefono': pasajero.telefono,
                    'correo': pasajero.correo,
                    'habitacion': detalle.habitacion.numero,
                    'es_responsable': pasajero.rut == hospedaje.responsable_id,
                    'folio': pasajero.documento.pk if pasajero.documento else None,
                    'fecha': pasajero.documento.fecha_emision if pasajero.documento else hospedaje.fecha_ingreso,
                })
        return render(request, 'consentimiento/imprimible.html', {
            'documentos': documentos,
            'dias_estadia': hospedaje.dias_estadia,
            'responsable': hospedaje.responsable.pasajero.nombre,
            'url_volver': reverse('hospedaje:detalle', args=[hospedaje.pk]),
            'texto_volver': f'Volver al hospedaje N° {hospedaje.pk}',
        })


class PagoHospedajeView(PersonalRequeridoMixin, View):
    """Paso 3 (RF10, RF11): pago simulado y check-in. Sin pago, la solicitud se anula."""

    template_name = 'hospedaje/pago.html'

    def _resumen(self, solicitud):
        ids = [a['habitacion_id'] for a in solicitud['asignaciones']]
        habitaciones = Habitacion.objects.in_bulk(ids)
        detalles = []
        total_pasajeros = 0
        for asignacion in solicitud['asignaciones']:
            pasajeros = [
                {**datos, 'es_responsable': datos['rut'] == solicitud['rut_responsable']}
                for datos in asignacion['pasajeros']
            ]
            total_pasajeros += len(pasajeros)
            detalles.append({'habitacion': habitaciones.get(asignacion['habitacion_id']), 'pasajeros': pasajeros})

        responsable = next(
            p for d in detalles for p in d['pasajeros'] if p['es_responsable']
        )
        dias = solicitud['dias_estadia']
        return {
            'detalles': detalles,
            'responsable': responsable,
            'dias_estadia': dias,
            'total_pasajeros': total_pasajeros,
            'costo_total': calcular_costo(total_pasajeros, dias),
            'tarifa': settings.TARIFA_POR_PASAJERO_DIA,
            'url_editar': reverse('hospedaje:registrar') + '?editar=1',
            'consentimientos_generados': consentimientos_generados(solicitud),
        }

    def _sin_solicitud(self, request):
        messages.warning(request, 'No hay un hospedaje en curso. Comienza un nuevo registro.')
        return redirect('hospedaje:registrar')

    def get(self, request):
        solicitud = request.session.get(SESION_SOLICITUD)
        if not solicitud:
            return self._sin_solicitud(request)
        return render(request, self.template_name, {**self._resumen(solicitud), 'form': PagoForm()})

    def post(self, request):
        solicitud = request.session.get(SESION_SOLICITUD)
        if not solicitud:
            return self._sin_solicitud(request)

        # El cliente no paga en el momento: la solicitud se descarta y no queda nada guardado.
        if request.POST.get('accion') == 'anular':
            del request.session[SESION_SOLICITUD]
            messages.info(
                request,
                'Hospedaje anulado: el cliente no realizó el pago. No se guardó ningún registro '
                'y las habitaciones siguen vacantes.',
            )
            return redirect('hospedaje:registrar')

        form = PagoForm(request.POST)
        error = None
        if not consentimientos_generados(solicitud):
            error = 'Antes de registrar el pago debes generar e imprimir los consentimientos de datos.'
        elif form.is_valid():
            medio = form.cleaned_data['medio']
            if medio == Pago.Medio.DEBITO:
                try:
                    validar_solicitud(
                        solicitud['dias_estadia'],
                        solicitud['asignaciones'],
                        solicitud['rut_responsable'],
                    )
                    total_pasajeros = sum(len(a['pasajeros']) for a in solicitud['asignaciones'])
                    monto = calcular_costo(total_pasajeros, solicitud['dias_estadia'])
                    return_url = request.build_absolute_uri(reverse('hospedaje:webpay_retorno'))
                    webpay = iniciar_pago_webpay(monto, return_url)
                except ValidationError as exc:
                    error = ' '.join(exc.messages)
                except Exception as exc:
                    error = f'No se pudo iniciar la transacción en Webpay: {exc}'
                else:
                    return render(request, 'hospedaje/webpay_redirigir.html', {
                        'url': webpay['url'],
                        'token': webpay['token'],
                        'monto': monto,
                    })
            else:
                try:
                    hospedaje = concretar_hospedaje(
                        recepcionista=request.user,
                        dias_estadia=solicitud['dias_estadia'],
                        asignaciones=solicitud['asignaciones'],
                        rut_responsable=solicitud['rut_responsable'],
                        medio=medio,
                    )
                except ValidationError as exc:
                    error = ' '.join(exc.messages)
                else:
                    del request.session[SESION_SOLICITUD]
                    messages.success(
                        request,
                        f'Pago registrado y check-in realizado. Hospedaje N° {hospedaje.pk} confirmado.',
                    )
                    return redirect('hospedaje:detalle', pk=hospedaje.pk)

        return render(request, self.template_name, {
            **self._resumen(solicitud),
            'form': form,
            'error': error,
        })


class DetalleHospedajeView(PersonalRequeridoMixin, DetailView):
    model = Hospedaje
    template_name = 'hospedaje/detalle.html'
    context_object_name = 'hospedaje'

    def get_queryset(self):
        return (
            Hospedaje.objects
            .select_related('responsable__pasajero', 'registrada_por', 'finalizada_por', 'pago')
            .prefetch_related('detalles__habitacion', 'detalles__pasajeros__documento')
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['costo_formateado'] = formatear_clp(self.object.costo_total)
        context['detalles'] = self.object.detalles.all()
        return context


class FinalizarHospedajeView(PersonalRequeridoMixin, View):
    """Registra el check-out: finaliza el hospedaje activo y deja sus habitaciones vacantes."""

    http_method_names = ['post']

    def post(self, request, pk):
        try:
            hospedaje = finalizar_hospedaje(pk, usuario=request.user)
        except Hospedaje.DoesNotExist:
            raise Http404
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(
                request,
                f'Check-out realizado. Hospedaje N° {hospedaje.pk} finalizado y habitaciones vacantes.',
            )
        return redirect('hospedaje:detalle', pk=pk)


@method_decorator(csrf_exempt, name='dispatch')
class WebpayRetornoView(PersonalRequeridoMixin, View):
    """Recibe el retorno desde Webpay Plus, confirma la transacción y concreta el hospedaje."""

    def get(self, request):
        return self._procesar_retorno(request)

    def post(self, request):
        return self._procesar_retorno(request)

    def _procesar_retorno(self, request):
        solicitud = request.session.get(SESION_SOLICITUD)
        if not solicitud:
            messages.warning(request, 'No hay un hospedaje en curso. Comienza un nuevo registro.')
            return redirect('hospedaje:registrar')

        token_ws = request.POST.get('token_ws') or request.GET.get('token_ws')
        tbk_token = request.POST.get('TBK_TOKEN') or request.GET.get('TBK_TOKEN')

        if tbk_token or not token_ws:
            messages.warning(
                request,
                'El pago en Webpay fue anulado. Puedes intentar nuevamente o elegir otro medio de pago.',
            )
            return redirect('hospedaje:pago')

        try:
            respuesta = confirmar_pago_webpay(token_ws)
        except Exception as exc:
            messages.error(request, f'Error al confirmar el pago en Webpay: {exc}')
            return redirect('hospedaje:pago')

        if respuesta.get('status') != 'AUTHORIZED' or respuesta.get('response_code') != 0:
            messages.error(
                request,
                'El pago fue rechazado por Webpay. Intenta con otra tarjeta u otro medio de pago.',
            )
            return redirect('hospedaje:pago')

        try:
            hospedaje = concretar_hospedaje(
                recepcionista=request.user,
                dias_estadia=solicitud['dias_estadia'],
                asignaciones=solicitud['asignaciones'],
                rut_responsable=solicitud['rut_responsable'],
                medio=Pago.Medio.DEBITO,
            )
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
            return redirect('hospedaje:pago')

        del request.session[SESION_SOLICITUD]
        messages.success(
            request,
            f'Pago con Webpay autorizado y check-in realizado. Hospedaje N° {hospedaje.pk} confirmado.',
        )
        return redirect('hospedaje:detalle', pk=hospedaje.pk)
