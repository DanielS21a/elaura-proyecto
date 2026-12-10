from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import FormView, ListView, UpdateView

from axes.models import AccessAttempt
from axes.utils import reset as axes_reset

from .forms import EditarPersonalForm, RegistrarPersonalForm
from .mixins import GerenteRequeridoMixin
from .models import Usuario


class UsuarioLoginView(LoginView):
    template_name = 'usuarios/login.html'
    redirect_authenticated_user = True
    # Destino por defecto tras iniciar sesión. Si la URL trae ?next=..., LoginView
    # respeta ese destino (por ejemplo, al llegar redirigido desde /habitaciones/registrar/).
    next_page = reverse_lazy('inicio')

    def form_invalid(self, form):
        # django-axes deja en el request cuántos intentos fallidos lleva este usuario.
        # Se cuentan igual exista o no el usuario, así que no revela qué cuentas existen.
        fallidos = getattr(self.request, 'axes_failures_since_start', None) or 0
        limite = settings.AXES_FAILURE_LIMIT
        return self.render_to_response(self.get_context_data(
            form=form,
            intentos_fallidos=fallidos,
            intentos_restantes=max(limite - fallidos, 0),
            intentos_limite=limite,
        ))


def usuarios_bloqueados():
    """Nombres de usuario con el acceso bloqueado ahora por intentos fallidos (django-axes)."""
    desde = timezone.now() - settings.AXES_COOLOFF_TIME
    return set(
        AccessAttempt.objects.filter(
            failures_since_start__gte=settings.AXES_FAILURE_LIMIT,
            attempt_time__gte=desde,
        ).values_list('username', flat=True)
    )


def respuesta_bloqueo_login(request, credentials, *args, **kwargs):
    """Pantalla que muestra django-axes cuando un usuario supera los intentos fallidos."""
    minutos = int(settings.AXES_COOLOFF_TIME.total_seconds() // 60)
    return render(
        request,
        'usuarios/bloqueado.html',
        {'intentos': settings.AXES_FAILURE_LIMIT, 'minutos': minutos},
        status=429,
    )


class UsuarioLogoutView(LogoutView):
    next_page = reverse_lazy('login')


class RegistrarPersonalView(GerenteRequeridoMixin, FormView):
    template_name = 'usuarios/registrar_personal.html'
    form_class = RegistrarPersonalForm
    success_url = reverse_lazy('lista_usuarios')

    def form_valid(self, form):
        usuario = form.save()
        messages.success(
            self.request,
            f'Usuario "{usuario.username}" creado correctamente con el rol {usuario.get_rol_display()}.',
        )
        return super().form_valid(form)


class ListaUsuariosView(GerenteRequeridoMixin, ListView):
    template_name = 'usuarios/lista.html'
    context_object_name = 'usuarios'

    def get_queryset(self):
        return Usuario.objects.filter(is_active=True).order_by('rol', 'nombre')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['total_gerentes'] = Usuario.objects.filter(
            rol=Usuario.Rol.GERENTE, is_active=True
        ).count()
        context['bloqueados'] = usuarios_bloqueados()
        return context


class EditarPersonalView(GerenteRequeridoMixin, UpdateView):
    form_class = EditarPersonalForm
    queryset = Usuario.objects.filter(is_active=True)
    template_name = 'usuarios/editar_personal.html'
    success_url = reverse_lazy('lista_usuarios')

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(
            self.request,
            f'Usuario "{self.object.username}" actualizado correctamente.',
        )
        return response


class EliminarPersonalView(GerenteRequeridoMixin, View):
    def post(self, request, pk):
        usuario = get_object_or_404(Usuario, pk=pk, is_active=True)

        if usuario.rol == Usuario.Rol.GERENTE:
            gerentes_activos = Usuario.objects.filter(
                rol=Usuario.Rol.GERENTE, is_active=True
            ).count()
            if gerentes_activos <= 1:
                messages.error(
                    request,
                    'No se puede eliminar al último gerente activo del sistema.',
                )
                return redirect('lista_usuarios')

        usuario.is_active = False
        usuario.save()
        messages.success(
            request,
            f'Usuario "{usuario.username}" eliminado correctamente.',
        )
        return redirect('lista_usuarios')


class DesbloquearPersonalView(GerenteRequeridoMixin, View):
    """Quita el bloqueo por intentos fallidos de inicio de sesión y reinicia el contador."""

    http_method_names = ['post']

    def post(self, request, pk):
        usuario = get_object_or_404(Usuario, pk=pk, is_active=True)
        if axes_reset(username=usuario.username):
            messages.success(
                request,
                f'Usuario "{usuario.username}" desbloqueado. Ya puede volver a iniciar sesión.',
            )
        else:
            messages.info(request, f'El usuario "{usuario.username}" no tenía intentos fallidos registrados.')
        return redirect('lista_usuarios')
