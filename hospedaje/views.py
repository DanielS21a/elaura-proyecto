from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import DetailView

from habitaciones.models import Habitacion
from usuarios.mixins import PersonalRequeridoMixin

from .forms import SolicitudHospedajeForm
from .models import Hospedaje
from .services import (
    anular_hospedaje,
    buscar_pasajero_por_rut,
    calcular_costo,
    proponer_habitaciones,
    registrar_hospedaje,
)


def formatear_clp(monto):
    return f'${monto:,}'.replace(',', '.') + ' CLP'


class BuscarPasajeroRutView(PersonalRequeridoMixin, View):
    def get(self, request):
        rut = request.GET.get('rut', '').strip()
        if not rut:
            return JsonResponse({'encontrado': False, 'nombre': ''})
        try:
            pasajero = buscar_pasajero_por_rut(rut)
        except ValidationError as exc:
            return JsonResponse({'encontrado': False, 'nombre': '', 'error': exc.message}, status=400)

        if pasajero is None:
            return JsonResponse({'encontrado': False, 'nombre': ''})
        return JsonResponse({'encontrado': True, 'nombre': pasajero.nombre, 'rut': pasajero.rut})


class RegistrarHospedajeView(PersonalRequeridoMixin, View):
    template_name = 'hospedaje/registrar.html'

    def _habitaciones_vacantes(self):
        return list(
            Habitacion.objects.filter(
                eliminada=False,
                estado=Habitacion.Disponibilidad.VACANTE,
            ).order_by('-capacidad', 'numero')
        )

    def _construir_filas_iniciales(self, cantidad_pasajeros, propuesta):
        asignaciones_iniciales = []
        for habitacion in propuesta:
            for _ in range(habitacion.capacidad):
                asignaciones_iniciales.append(habitacion.id)

        filas = []
        for i in range(cantidad_pasajeros):
            hab_id = asignaciones_iniciales[i] if i < len(asignaciones_iniciales) else ''
            filas.append({
                'indice': i,
                'numero': i + 1,
                'rut': '',
                'nombre': '',
                'habitacion_id': hab_id,
            })
        return filas

    def get(self, request):
        return render(request, self.template_name, {
            'paso': 1,
            'form': SolicitudHospedajeForm(),
        })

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
            costo_estimado = calcular_costo(cantidad, dias)

            if not propuesta:
                messages.error(
                    request,
                    f'No hay suficiente capacidad en habitaciones vacantes para {cantidad} pasajero(s).',
                )
                return render(request, self.template_name, {'paso': 1, 'form': form})

            return render(request, self.template_name, {
                'paso': 2,
                'form': form,
                'cantidad_pasajeros': cantidad,
                'dias_estadia': dias,
                'costo_estimado': formatear_clp(costo_estimado),
                'habitaciones_vacantes': self._habitaciones_vacantes(),
                'ids_propuestas': [h.id for h in propuesta],
                'filas_pasajeros': self._construir_filas_iniciales(cantidad, propuesta),
                'responsable_indice': 0,
            })

        # Paso 2: confirmar datos de pasajeros, habitación asignada, responsable y registrar.
        cantidad = int(request.POST.get('cantidad_pasajeros', 1))
        dias = int(request.POST.get('dias_estadia', 1))
        responsable_indice = int(request.POST.get('responsable', 0))

        filas = []
        asignaciones_por_hab = {}
        rut_responsable = ''
        error = None

        for i in range(cantidad):
            rut = request.POST.get(f'rut_{i}', '').strip()
            nombre = request.POST.get(f'nombre_{i}', '').strip()
            hab_raw = request.POST.get(f'habitacion_{i}', '')
            hab_id = int(hab_raw) if hab_raw.isdigit() else ''

            filas.append({
                'indice': i,
                'numero': i + 1,
                'rut': rut,
                'nombre': nombre,
                'habitacion_id': hab_id,
            })

            if i == responsable_indice:
                rut_responsable = rut

            if hab_id:
                asignaciones_por_hab.setdefault(hab_id, []).append({'rut': rut, 'nombre': nombre})
            else:
                error = 'Todos los pasajeros deben tener una habitación seleccionada.'

        if not error:
            asignaciones = [
                {'habitacion_id': h_id, 'pasajeros': pasajeros}
                for h_id, pasajeros in asignaciones_por_hab.items()
            ]
            try:
                hospedaje = registrar_hospedaje(
                    recepcionista=request.user,
                    dias_estadia=dias,
                    asignaciones=asignaciones,
                    rut_responsable=rut_responsable,
                )
                messages.success(request, f'Hospedaje N° {hospedaje.pk} registrado correctamente.')
                return redirect('hospedaje:detalle', pk=hospedaje.pk)
            except ValidationError as exc:
                error = ' '.join(exc.messages)

        return render(request, self.template_name, {
            'paso': 2,
            'error': error,
            'cantidad_pasajeros': cantidad,
            'dias_estadia': dias,
            'costo_estimado': formatear_clp(calcular_costo(cantidad, dias)),
            'habitaciones_vacantes': self._habitaciones_vacantes(),
            'ids_propuestas': list(asignaciones_por_hab.keys()),
            'filas_pasajeros': filas,
            'responsable_indice': responsable_indice,
        })


class DetalleHospedajeView(PersonalRequeridoMixin, DetailView):
    model = Hospedaje
    template_name = 'hospedaje/detalle.html'
    context_object_name = 'hospedaje'

    def get_queryset(self):
        return (
            Hospedaje.objects
            .select_related('responsable__pasajero', 'registrada_por', 'pago')
            .prefetch_related('detalles__habitacion', 'detalles__pasajeros')
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['costo_formateado'] = formatear_clp(self.object.costo_total)
        context['detalles'] = self.object.detalles.all()
        return context


class AnularHospedajeView(PersonalRequeridoMixin, View):
    """Anula un hospedaje sin pago y vuelve sus habitaciones a vacante."""

    def post(self, request, pk):
        hospedaje = get_object_or_404(Hospedaje, pk=pk)
        try:
            anular_hospedaje(hospedaje)
            messages.success(
                request,
                f'Hospedaje N° {hospedaje.pk} anulado correctamente. Las habitaciones quedaron vacantes.',
            )
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        return redirect('hospedaje:detalle', pk=hospedaje.pk)
