from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, Max, OuterRef, Q
from django.utils import timezone

from .models import Habitacion


class NumeroDuplicadoError(Exception):
    """Ya existe una habitación no eliminada con el mismo número (RN15)."""


class HabitacionOcupadaError(Exception):
    """La operación no se permite mientras la habitación está ocupada (RN14)."""


def numero_en_uso(numero, excluir_pk=None):
    habitaciones = Habitacion.objects.filter(numero=numero, eliminada=False)
    if excluir_pk is not None:
        habitaciones = habitaciones.exclude(pk=excluir_pk)
    return habitaciones.exists()


def listar_habitaciones():
    return Habitacion.objects.filter(eliminada=False).order_by('numero')


def listar_habitaciones_eliminadas():
    """Habitaciones eliminadas lógicamente (RN12), con un resumen de sus hospedajes.

    Incluye ``numero_en_uso`` para saber si existe una habitación activa con el mismo
    número (en cuyo caso no se puede restaurar, RN15).
    """
    validos = ~Q(detalles__hospedaje__estado='ANULADA')
    activa_con_mismo_numero = Habitacion.objects.filter(
        numero=OuterRef('numero'), eliminada=False
    )
    return (
        Habitacion.objects.filter(eliminada=True)
        .select_related('eliminada_por', 'editada_por')
        .annotate(
            total_hospedajes=Count('detalles', filter=validos),
            ultima_salida=Max('detalles__hospedaje__fecha_salida', filter=validos),
            numero_en_uso=Exists(activa_con_mismo_numero),
        )
        .order_by('numero', '-pk')
    )


def registrar_habitacion(gerente, numero, capacidad, orientacion):
    """Crea una habitación vacante a nombre del gerente que la registra."""
    if numero_en_uso(numero):
        raise NumeroDuplicadoError
    try:
        with transaction.atomic():
            return Habitacion.objects.create(
                numero=numero,
                capacidad=capacidad,
                orientacion=orientacion,
                registrada_por=gerente,
            )
    except IntegrityError as exc:
        # Otro gerente pudo registrar el mismo número después de la consulta.
        if numero_en_uso(numero):
            raise NumeroDuplicadoError from exc
        raise


def modificar_habitacion(pk, numero, capacidad, orientacion, usuario=None):
    """Actualiza los datos de una habitación no eliminada (RF02).

    Una habitación ocupada no se puede modificar: sus pasajeros se asignaron
    con los datos vigentes (número, capacidad y orientación) (RN03).
    """
    try:
        with transaction.atomic():
            habitacion = Habitacion.objects.select_for_update().get(
                pk=pk, eliminada=False
            )
            if not habitacion.esta_vacante():
                raise HabitacionOcupadaError
            if numero_en_uso(numero, excluir_pk=pk):
                raise NumeroDuplicadoError
            habitacion.numero = numero
            habitacion.capacidad = capacidad
            habitacion.orientacion = orientacion
            habitacion.editada_por = usuario
            habitacion.fecha_modificacion = timezone.now()
            habitacion.save(update_fields=[
                'numero', 'capacidad', 'orientacion', 'editada_por', 'fecha_modificacion',
            ])
            return habitacion
    except IntegrityError as exc:
        if numero_en_uso(numero, excluir_pk=pk):
            raise NumeroDuplicadoError from exc
        raise


def eliminar_habitacion(pk, usuario=None):
    """Marca la habitación como eliminada para conservar su historial (RF03, RN12).

    Una habitación ocupada no se puede eliminar.
    """
    with transaction.atomic():
        habitacion = Habitacion.objects.select_for_update().get(pk=pk, eliminada=False)
        if not habitacion.esta_vacante():
            raise HabitacionOcupadaError
        habitacion.eliminada = True
        habitacion.eliminada_por = usuario
        habitacion.fecha_eliminacion = timezone.now()
        habitacion.save(update_fields=['eliminada', 'eliminada_por', 'fecha_eliminacion'])
        return habitacion


def restaurar_habitacion(pk):
    """Deshace la eliminación lógica de una habitación, si su número está libre (RN15).

    No se puede restaurar si ya existe otra habitación activa con el mismo número.
    """
    try:
        with transaction.atomic():
            habitacion = Habitacion.objects.select_for_update().get(pk=pk, eliminada=True)
            if numero_en_uso(habitacion.numero):
                raise NumeroDuplicadoError
            habitacion.eliminada = False
            habitacion.eliminada_por = None
            habitacion.fecha_eliminacion = None
            habitacion.save(update_fields=['eliminada', 'eliminada_por', 'fecha_eliminacion'])
            return habitacion
    except IntegrityError as exc:
        # Otra operación registró el mismo número mientras se restauraba.
        raise NumeroDuplicadoError from exc
