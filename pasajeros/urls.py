from django.urls import path

from .views import DetallePasajeroView, ListaPasajerosView, PasajerosHospedadosView

app_name = 'pasajeros'

urlpatterns = [
    path('', PasajerosHospedadosView.as_view(), name='hospedados'),
    path('historial/', ListaPasajerosView.as_view(), name='lista'),
    path('<str:rut>/', DetallePasajeroView.as_view(), name='detalle'),
]
