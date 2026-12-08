from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.views.generic import ListView

from usuarios.mixins import PersonalRequeridoMixin

from .forms import FiltroPagosForm
from .models import Pago


class HistorialPagosView(PersonalRequeridoMixin, ListView):
    """Historial de los pagos recibidos por el hotel, con filtros y totales."""

    template_name = 'pagos/historial.html'
    context_object_name = 'pagos'
    paginate_by = 25

    def get_queryset(self):
        self.filtros = FiltroPagosForm(self.request.GET or None)
        pagos = (
            Pago.objects
            .select_related('hospedaje__responsable__pasajero', 'hospedaje__registrada_por')
            .annotate(total_pasajeros=Count('hospedaje__detalles__pasajeros', distinct=True))
            .order_by('-fecha_hora', '-pk')
        )

        if self.filtros.is_valid():
            datos = self.filtros.cleaned_data
            texto = datos['q'].strip()
            if texto:
                busqueda = (
                    Q(hospedaje__responsable__pasajero__nombre__icontains=texto)
                    | Q(hospedaje__responsable__pasajero__rut__icontains=texto.replace('.', '').upper())
                )
                if texto.isdigit():
                    busqueda |= Q(hospedaje__pk=int(texto)) | Q(pk=int(texto))
                pagos = pagos.filter(busqueda)
            if datos['medio']:
                pagos = pagos.filter(medio=datos['medio'])
            if datos['desde']:
                pagos = pagos.filter(fecha_hora__date__gte=datos['desde'])
            if datos['hasta']:
                pagos = pagos.filter(fecha_hora__date__lte=datos['hasta'])

        return pagos

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        totales = self.object_list.aggregate(total=Sum('monto'), cantidad=Count('pk', distinct=True))
        total = totales['total'] or 0
        cantidad = totales['cantidad']
        recaudado_hoy = (
            Pago.objects.filter(fecha_hora__date=timezone.localdate()).aggregate(total=Sum('monto'))['total']
            or 0
        )

        # Conserva los filtros al cambiar de página.
        parametros = self.request.GET.copy()
        parametros.pop('page', None)

        context.update({
            'filtros': self.filtros,
            'hay_filtros': any(v for k, v in self.request.GET.items() if k != 'page'),
            'total_recaudado': total,
            'cantidad_pagos': cantidad,
            'promedio': total // cantidad if cantidad else 0,
            'recaudado_hoy': recaudado_hoy,
            'parametros': parametros.urlencode(),
        })
        return context
