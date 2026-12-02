from django.urls import path
from .views import (
    EditarPersonalView,
    EliminarPersonalView,
    ListaUsuariosView,
    RegistrarPersonalView,
    UsuarioLoginView,
    UsuarioLogoutView,
    panel_view,
)

urlpatterns = [
    path('', panel_view, name='home'),
    path('panel/', panel_view, name='panel'),
    path('login/', UsuarioLoginView.as_view(), name='login'),
    path('logout/', UsuarioLogoutView.as_view(), name='logout'),
    path('usuarios/registrar/', RegistrarPersonalView.as_view(), name='registrar_personal'),
    path('usuarios/', ListaUsuariosView.as_view(), name='lista_usuarios'),
    path('usuarios/<int:pk>/editar/', EditarPersonalView.as_view(), name='editar_personal'),
    path('usuarios/<int:pk>/eliminar/', EliminarPersonalView.as_view(), name='eliminar_personal'),
]
