from django.urls import path

from .views import (
    AnularHospedajeView,
    BuscarPasajeroRutView,
    DetalleHospedajeView,
    RegistrarHospedajeView,
)

app_name = 'hospedaje'

urlpatterns = [
    path('registrar/', RegistrarHospedajeView.as_view(), name='registrar'),
    path('<int:pk>/', DetalleHospedajeView.as_view(), name='detalle'),
    path('<int:pk>/anular/', AnularHospedajeView.as_view(), name='anular'),
    path('api/buscar-pasajero/', BuscarPasajeroRutView.as_view(), name='buscar_pasajero'),
]
