from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import DetailView, FormView, ListView

from hospedaje.models import Hospedaje

from usuarios.mixins import GerenteRequeridoMixin, PersonalRequeridoMixin

from . import services
from .forms import HabitacionForm
from .models import Habitacion


class HabitacionListView(PersonalRequeridoMixin, ListView):
    template_name = 'habitaciones/lista.html'
    context_object_name = 'habitaciones'

    def get_queryset(self):
        return services.listar_habitaciones()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        habitaciones = context['habitaciones']
        vacantes = sum(h.esta_vacante() for h in habitaciones)
        context.update(
            total=len(habitaciones),
            vacantes=vacantes,
            ocupadas=len(habitaciones) - vacantes,
            capacidad_total=sum(h.capacidad for h in habitaciones),
            orientaciones=Habitacion.Orientacion.choices,
            estados=Habitacion.Disponibilidad.choices,
        )
        return context


class HabitacionEliminadasView(PersonalRequeridoMixin, ListView):
    """Habitaciones eliminadas lógicamente, para consultar su historial (RN12)."""

    template_name = 'habitaciones/eliminadas.html'
    context_object_name = 'habitaciones'

    def get_queryset(self):
        return services.listar_habitaciones_eliminadas()


class HabitacionHistorialView(PersonalRequeridoMixin, DetailView):
    """HU17: hospedajes que ha tenido una habitación, del más reciente al más antiguo.
    Incluye habitaciones eliminadas, porque su historial se conserva (RN12)."""

    template_name = 'habitaciones/historial.html'
    context_object_name = 'habitacion'
    queryset = Habitacion.objects.all()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        detalles = list(
            self.object.detalles
            .select_related('hospedaje__responsable__pasajero', 'hospedaje__finalizada_por')
            .prefetch_related('pasajeros')
            .order_by('-hospedaje__fecha_ingreso', '-hospedaje__pk')
        )
        validos = [d for d in detalles if d.hospedaje.estado != Hospedaje.Estado.ANULADA]
        context.update(
            historial=detalles,
            total_hospedajes=len(validos),
            dias_ocupada=sum(d.hospedaje.dias_estadia for d in validos),
            pasajeros_distintos=len({p.rut for d in validos for p in d.pasajeros.all()}),
            estadia_actual=next(
                (d for d in detalles if d.hospedaje.estado == Hospedaje.Estado.ACTIVA), None
            ),
        )
        return context


class HabitacionCreateView(GerenteRequeridoMixin, FormView):
    template_name = 'habitaciones/registrar.html'
    form_class = HabitacionForm
    success_url = reverse_lazy('habitaciones:lista')

    def form_valid(self, form):
        try:
            habitacion = services.registrar_habitacion(
                gerente=self.request.user, **form.cleaned_data
            )
        except services.NumeroDuplicadoError:
            form.add_error('numero', 'Ya existe una habitación con este número.')
            return self.form_invalid(form)
        messages.success(
            self.request, f'La habitación {habitacion.numero} se registró correctamente.'
        )
        if 'guardar_y_agregar' in self.request.POST:
            return redirect('habitaciones:registrar')
        return redirect(self.get_success_url())


class HabitacionUpdateView(GerenteRequeridoMixin, FormView):
    template_name = 'habitaciones/registrar.html'
    form_class = HabitacionForm
    success_url = reverse_lazy('habitaciones:lista')

    def dispatch(self, request, *args, **kwargs):
        # Primero se valida la sesión y el rol, y recién después se busca la habitación.
        if request.user.is_authenticated and self.test_func():
            self.habitacion = get_object_or_404(
                Habitacion, pk=kwargs['pk'], eliminada=False
            )
            if not self.habitacion.esta_vacante():
                return self.rechazar_ocupada()
        return super().dispatch(request, *args, **kwargs)

    def rechazar_ocupada(self):
        messages.error(
            self.request,
            f'La habitación {self.habitacion.numero} está ocupada: no se puede editar '
            'hasta que quede vacante.',
        )
        return redirect('habitaciones:lista')

    def get_form_kwargs(self):
        # Se entrega una copia para que la validación no altere el objeto que muestra la plantilla.
        kwargs = super().get_form_kwargs()
        kwargs['instance'] = Habitacion.objects.get(pk=self.habitacion.pk)
        return kwargs

    def get_context_data(self, **kwargs):
        return super().get_context_data(habitacion=self.habitacion, **kwargs)

    def form_valid(self, form):
        try:
            habitacion = services.modificar_habitacion(
                self.habitacion.pk, **form.cleaned_data, usuario=self.request.user
            )
        except services.NumeroDuplicadoError:
            form.add_error('numero', 'Ya existe una habitación con este número.')
            return self.form_invalid(form)
        except services.HabitacionOcupadaError:
            # Se ocupó mientras el gerente tenía abierto el formulario.
            return self.rechazar_ocupada()
        except Habitacion.DoesNotExist:
            raise Http404
        messages.success(
            self.request, f'La habitación {habitacion.numero} se modificó correctamente.'
        )
        return redirect(self.get_success_url())


class HabitacionDeleteView(GerenteRequeridoMixin, View):
    """Eliminación lógica: solo acepta POST desde el diálogo de confirmación."""

    http_method_names = ['post']

    def post(self, request, pk):
        try:
            habitacion = services.eliminar_habitacion(pk, usuario=request.user)
        except Habitacion.DoesNotExist:
            raise Http404
        except services.HabitacionOcupadaError:
            messages.error(
                request, 'No se puede eliminar una habitación ocupada.'
            )
        else:
            messages.success(
                request, f'La habitación {habitacion.numero} se eliminó correctamente.'
            )
        return redirect('habitaciones:lista')


class HabitacionRestaurarView(GerenteRequeridoMixin, View):
    """Deshace la eliminación lógica, si no hay otra habitación activa con ese número."""

    http_method_names = ['post']

    def post(self, request, pk):
        try:
            habitacion = services.restaurar_habitacion(pk)
        except Habitacion.DoesNotExist:
            raise Http404
        except services.NumeroDuplicadoError:
            messages.error(
                request,
                'No se puede restaurar la habitación: ya existe una habitación activa '
                'con ese número.',
            )
        else:
            messages.success(
                request, f'La habitación {habitacion.numero} se restauró correctamente.'
            )
        return redirect('habitaciones:eliminadas')
