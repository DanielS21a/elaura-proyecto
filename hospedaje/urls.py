from django.urls import path

from .views import (
    BuscarPasajeroRutView,
    ConsentimientosHospedajeView,
    ConsentimientosSolicitudView,
    DetalleHospedajeView,
    PagoHospedajeView,
    RegistrarHospedajeView,
)

app_name = 'hospedaje'

urlpatterns = [
    path('registrar/', RegistrarHospedajeView.as_view(), name='registrar'),
    path('registrar/pago/', PagoHospedajeView.as_view(), name='pago'),
    path('registrar/consentimientos/', ConsentimientosSolicitudView.as_view(), name='consentimientos'),
    path('<int:pk>/', DetalleHospedajeView.as_view(), name='detalle'),
    path('<int:pk>/consentimientos/', ConsentimientosHospedajeView.as_view(), name='consentimientos_hospedaje'),
    path('api/buscar-pasajero/', BuscarPasajeroRutView.as_view(), name='buscar_pasajero'),
]
