from django.db.models import Count, Exists, Max, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.generic import DetailView, ListView, TemplateView

from hospedaje.models import DetalleHospedaje, Hospedaje
from usuarios.mixins import PersonalRequeridoMixin

from .models import Pasajero


class PasajerosHospedadosView(PersonalRequeridoMixin, TemplateView):
    """RF14 / HU16: pasajeros que están hospedados ahora (hospedaje activo y pagado)."""

    template_name = 'pasajeros/hospedados.html'

    def _filas(self, detalles):
        filas = []
        for detalle in detalles:
            for pasajero in detalle.pasajeros.all():
                filas.append({
                    'pasajero': pasajero,
                    'habitacion': detalle.habitacion,
                    'hospedaje': detalle.hospedaje,
                    'es_responsable': pasajero.rut == detalle.hospedaje.responsable_id,
                })
        return filas

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        detalles = (
            DetalleHospedaje.objects
            .filter(
                hospedaje__estado=Hospedaje.Estado.ACTIVA,
                hospedaje__eliminada=False,
                hospedaje__pago__isnull=False,
            )
            .select_related('hospedaje', 'habitacion')
            .prefetch_related('pasajeros')
            .order_by('habitacion__numero')
        )
        con_checkin = list(detalles)

        hoy = timezone.localdate()
        hospedajes_activos = {d.hospedaje for d in con_checkin}

        context.update({
            'hospedados': self._filas(con_checkin),
            'habitaciones_ocupadas': len(con_checkin),
            'total_hospedajes': len(hospedajes_activos),
            'salidas_hoy': sum(
                1 for h in hospedajes_activos if timezone.localdate(h.fecha_salida) == hoy
            ),
        })
        context['total_hospedados'] = len(context['hospedados'])
        return context


class ListaPasajerosView(PersonalRequeridoMixin, ListView):
    """Historial de pasajeros: todos los pasajeros registrados en el hotel."""

    template_name = 'pasajeros/lista.html'
    context_object_name = 'pasajeros'

    def get_queryset(self):
        hospedaje_valido = Q(detalles__hospedaje__eliminada=False)
        hospedado_ahora = DetalleHospedaje.objects.filter(
            pasajeros=OuterRef('pk'),
            hospedaje__estado=Hospedaje.Estado.ACTIVA,
            hospedaje__eliminada=False,
            hospedaje__pago__isnull=False,
        )
        ultimo_hospedaje = (
            DetalleHospedaje.objects.filter(
                pasajeros=OuterRef('pk'),
                hospedaje__eliminada=False,
            )
            .order_by('-hospedaje__fecha_ingreso', '-hospedaje__pk')
            .values('hospedaje__pk')[:1]
        )
        return (
            Pasajero.objects
            .annotate(
                total_estadias=Count('detalles__hospedaje', filter=hospedaje_valido, distinct=True),
                ultima_estadia=Max('detalles__hospedaje__fecha_ingreso', filter=hospedaje_valido),
                hospedado=Exists(hospedado_ahora),
                ultimo_hospedaje=Subquery(ultimo_hospedaje),
            )
            .order_by('nombre')
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['total_hospedados'] = sum(1 for p in context['pasajeros'] if p.hospedado)
        return context


class DetallePasajeroView(PersonalRequeridoMixin, DetailView):
    """Datos del pasajero y su historial de hospedajes."""

    template_name = 'pasajeros/detalle.html'
    context_object_name = 'pasajero'

    def get_object(self, queryset=None):
        return get_object_or_404(
            Pasajero.objects.select_related('documento'), rut=self.kwargs['rut']
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        pasajero = self.object
        detalles = (
            pasajero.detalles
            .select_related('hospedaje__responsable__pasajero', 'hospedaje__finalizada_por', 'habitacion')
            .order_by('-hospedaje__fecha_ingreso', '-hospedaje__pk')
        )

        historial = []
        for detalle in detalles:
            hospedaje = detalle.hospedaje
            historial.append({
                'hospedaje': hospedaje,
                'habitacion': detalle.habitacion,
                'estado': hospedaje.estado,
                'es_responsable': hospedaje.responsable_id == pasajero.rut,
                'responsable': hospedaje.responsable.pasajero,
            })

        validas = [f for f in historial if f['estado'] != Hospedaje.Estado.ANULADA]
        context.update({
            'historial': historial,
            'total_estadias': len(validas),
            'dias_hospedado': sum(f['hospedaje'].dias_estadia for f in validas),
            'veces_responsable': sum(1 for f in validas if f['es_responsable']),
            'estadia_actual': next((f for f in historial if f['estado'] == Hospedaje.Estado.ACTIVA), None),
        })
        return context
