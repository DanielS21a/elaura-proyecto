from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import FormView, ListView, UpdateView

from .forms import EditarPersonalForm, RegistrarPersonalForm
from .mixins import GerenteRequeridoMixin
from .models import Usuario


class UsuarioLoginView(LoginView):
    template_name = 'usuarios/login.html'
    redirect_authenticated_user = True
    # Destino por defecto tras iniciar sesión. Si la URL trae ?next=..., LoginView
    # respeta ese destino (por ejemplo, al llegar redirigido desde /habitaciones/registrar/).
    next_page = reverse_lazy('habitaciones:lista')


class UsuarioLogoutView(LogoutView):
    next_page = reverse_lazy('login')


@login_required
def panel_view(request):
    # get_rol_display() devuelve la etiqueta legible del choice ('Gerente', 'Recepcionista').
    rol = request.user.get_rol_display() or 'Sin rol asignado'
    return render(request, 'usuarios/panel.html', {'rol': rol})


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
