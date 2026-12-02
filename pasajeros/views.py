# pasajeros/views.py
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from hospedaje.models import Hospedaje, DetalleHospedaje

PasajeroEnDetalle = DetalleHospedaje.pasajeros.through


@login_required
def lista(request):
    busqueda = request.GET.get("q", "").strip()

    filas = (
        PasajeroEnDetalle.objects
        .filter(
            detallehospedaje__hospedaje__estado=Hospedaje.Estado.ACTIVA,
            detallehospedaje__hospedaje__eliminada=False,
            detallehospedaje__hospedaje__pago__isnull=False,
        )
        .select_related("pasajero", "detallehospedaje__habitacion")
        .order_by("pasajero__nombre")
    )

    if busqueda:
        filas = filas.filter(pasajero__nombre__icontains=busqueda)

    return render(request, "pasajeros/lista.html", {
        "filas": filas,
        "busqueda": busqueda,
    })