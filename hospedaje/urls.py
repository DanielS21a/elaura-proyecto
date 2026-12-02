from django.urls import path

from .views import (
    BuscarPasajeroRutView,
    DetalleHospedajeView,
    RegistrarHospedajeView,
)

app_name = 'hospedaje'

urlpatterns = [
    path('registrar/', RegistrarHospedajeView.as_view(), name='registrar'),
    path('<int:pk>/', DetalleHospedajeView.as_view(), name='detalle'),
    path('api/buscar-pasajero/', BuscarPasajeroRutView.as_view(), name='buscar_pasajero'),
]
