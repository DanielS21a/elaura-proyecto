from django.urls import path
from django.views.generic import RedirectView

from .views import (
    DesbloquearPersonalView,
    EditarMiCuentaView,
    EditarPersonalView,
    EliminarPersonalView,
    ListaUsuariosView,
    MiCuentaView,
    PerfilUsuarioView,
    RegistrarPersonalView,
    RestaurarPersonalView,
    UsuarioLoginView,
    UsuarioLogoutView,
)

urlpatterns = [
    path('', RedirectView.as_view(pattern_name='inicio'), name='home'),
    path('login/', UsuarioLoginView.as_view(), name='login'),
    path('logout/', UsuarioLogoutView.as_view(), name='logout'),
    path('mi-cuenta/', MiCuentaView.as_view(), name='mi_cuenta'),
    path('mi-cuenta/editar/', EditarMiCuentaView.as_view(), name='editar_mi_cuenta'),
    path('usuarios/registrar/', RegistrarPersonalView.as_view(), name='registrar_personal'),
    path('usuarios/', ListaUsuariosView.as_view(), name='lista_usuarios'),
    path('usuarios/<int:pk>/', PerfilUsuarioView.as_view(), name='perfil_personal'),
    path('usuarios/<int:pk>/editar/', EditarPersonalView.as_view(), name='editar_personal'),
    path('usuarios/<int:pk>/eliminar/', EliminarPersonalView.as_view(), name='eliminar_personal'),
    path('usuarios/<int:pk>/restaurar/', RestaurarPersonalView.as_view(), name='restaurar_personal'),
    path('usuarios/<int:pk>/desbloquear/', DesbloquearPersonalView.as_view(), name='desbloquear_personal'),
]
