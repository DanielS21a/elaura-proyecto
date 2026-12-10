from django.urls import path
from django.views.generic import RedirectView

from .views import (
    DesbloquearPersonalView,
    EditarPersonalView,
    EliminarPersonalView,
    ListaUsuariosView,
    RegistrarPersonalView,
    UsuarioLoginView,
    UsuarioLogoutView,
)

urlpatterns = [
    # /usuarios/ no tiene página propia: lleva al inicio del sistema.
    path('', RedirectView.as_view(pattern_name='inicio'), name='home'),
    path('login/', UsuarioLoginView.as_view(), name='login'),
    path('logout/', UsuarioLogoutView.as_view(), name='logout'),
    path('usuarios/registrar/', RegistrarPersonalView.as_view(), name='registrar_personal'),
    path('usuarios/', ListaUsuariosView.as_view(), name='lista_usuarios'),
    path('usuarios/<int:pk>/editar/', EditarPersonalView.as_view(), name='editar_personal'),
    path('usuarios/<int:pk>/eliminar/', EliminarPersonalView.as_view(), name='eliminar_personal'),
    path('usuarios/<int:pk>/desbloquear/', DesbloquearPersonalView.as_view(), name='desbloquear_personal'),
]
