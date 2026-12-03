"""Servicios de negocio del hospedaje.

Las reglas viven aquí y no en las vistas ni en los modelos.
"""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from consentimiento.models import DocumentoConsentimiento
from habitaciones.models import Habitacion
from pagos.models import Pago
from pasajeros.models import Pasajero, Responsable

from .models import DetalleHospedaje, Hospedaje


# Limpia el RUT, valida el dígito verificador (módulo 11) y lo devuelve como 12345678-K.
def normalizar_y_validar_rut(rut):
    if not rut:
        raise ValidationError('El RUT es obligatorio.')

    rut = rut.replace('.', '').replace(' ', '').replace('-', '').upper()

    if len(rut) < 8 or len(rut) > 9:
        raise ValidationError('El RUT no tiene un largo válido.')

    cuerpo = rut[:-1]
    digito = rut[-1]

    if not cuerpo.isdigit():
        raise ValidationError('El RUT solo puede tener números antes del dígito verificador.')

    # Se multiplica de derecha a izquierda por 2, 3, 4, 5, 6, 7, 2, 3...
    suma = 0
    multiplicador = 2
    for numero in reversed(cuerpo):
        suma += int(numero) * multiplicador
        multiplicador += 1
        if multiplicador > 7:
            multiplicador = 2

    resultado = 11 - (suma % 11)
    if resultado == 11:
        esperado = '0'
    elif resultado == 10:
        esperado = 'K'
    else:
        esperado = str(resultado)

    if digito != esperado:
        raise ValidationError('El RUT es inválido: el dígito verificador no coincide.')

    return cuerpo + '-' + digito


# Busca un pasajero por su RUT; devuelve el Pasajero o None si no existe.
def buscar_pasajero_por_rut(rut):
    rut = normalizar_y_validar_rut(rut)
    return Pasajero.objects.filter(rut=rut).first()


# Propone habitaciones vacantes para n_pasajeros (prioriza suma exacta y, si no hay, el menor exceso de camas).
def proponer_habitaciones(n_pasajeros):
    if n_pasajeros < 1:
        return []

    habitaciones = list(
        Habitacion.objects.filter(
            eliminada=False,
            estado=Habitacion.Disponibilidad.VACANTE,
        ).order_by('-capacidad', 'numero')
    )

    capacidad_total = sum(h.capacidad for h in habitaciones)
    if capacidad_total < n_pasajeros:
        return []

    # Busca una combinación cuya suma de capacidades sea igual al objetivo.
    def buscar_exacta(indice, faltan):
        if faltan == 0:
            return []
        if indice >= len(habitaciones) or faltan < 0:
            return None

        habitacion = habitaciones[indice]
        # Primero intenta incluir la habitación actual (prioriza mayor capacidad).
        if habitacion.capacidad <= faltan:
            resultado = buscar_exacta(indice + 1, faltan - habitacion.capacidad)
            if resultado is not None:
                return [habitacion] + resultado

        # Si con esa habitación no se logra sumar el objetivo, prueba saltándola.
        return buscar_exacta(indice + 1, faltan)

    # Intenta primero suma exacta (objetivo = n_pasajeros); si no hay, prueba con 1, 2... camas extra.
    for objetivo in range(n_pasajeros, capacidad_total + 1):
        propuesta = buscar_exacta(0, objetivo)
        if propuesta is not None:
            return propuesta

    return []


# Calcula el costo total: pasajeros x días x tarifa por pasajero por día.
def calcular_costo(n_pasajeros, dias_estadia):
    return n_pasajeros * dias_estadia * settings.TARIFA_POR_PASAJERO_DIA


# Registra un hospedaje con sus habitaciones y pasajeros, y deja las habitaciones ocupadas.
# asignaciones = [{'habitacion_id': 1, 'pasajeros': [{'rut': ..., 'nombre': ..., 'telefono': ..., 'correo': ...}]}]
@transaction.atomic
def registrar_hospedaje(recepcionista, dias_estadia, asignaciones, rut_responsable):
    if dias_estadia < 1:
        raise ValidationError('Los días de estadía deben ser al menos 1.')

    if not asignaciones:
        raise ValidationError('Debe asignar al menos una habitación.')

    rut_responsable = normalizar_y_validar_rut(rut_responsable)

    # Se normalizan los RUT y se revisa que no haya repetidos.
    ruts = []
    ids_habitaciones = []
    for asignacion in asignaciones:
        ids_habitaciones.append(asignacion['habitacion_id'])
        for datos in asignacion['pasajeros']:
            datos['rut'] = normalizar_y_validar_rut(datos['rut'])
            if datos['rut'] in ruts:
                raise ValidationError('Un pasajero no puede repetirse en el hospedaje.')
            if not datos.get('nombre'):
                raise ValidationError('Todos los pasajeros deben tener nombre.')
            ruts.append(datos['rut'])

    if len(ids_habitaciones) != len(set(ids_habitaciones)):
        raise ValidationError('Una habitación no puede asignarse dos veces.')

    # RN07: el responsable debe ser uno de los pasajeros.
    if rut_responsable not in ruts:
        raise ValidationError('El responsable debe estar entre los pasajeros del hospedaje.')

    # Se bloquean las habitaciones para que nadie más las tome al mismo tiempo.
    habitaciones = Habitacion.objects.select_for_update().filter(
        id__in=ids_habitaciones,
        eliminada=False,
    )
    habitaciones_por_id = {}
    for habitacion in habitaciones:
        habitaciones_por_id[habitacion.id] = habitacion

    if len(habitaciones_por_id) != len(ids_habitaciones):
        raise ValidationError('Alguna habitación no existe o fue eliminada.')

    # Cada habitación debe estar vacante y no superar su capacidad máxima.
    for asignacion in asignaciones:
        habitacion = habitaciones_por_id[asignacion['habitacion_id']]
        if habitacion.estado != Habitacion.Disponibilidad.VACANTE:
            raise ValidationError(f'La habitación {habitacion.numero} no está vacante.')
        if len(asignacion['pasajeros']) < 1 or len(asignacion['pasajeros']) > habitacion.capacidad:
            raise ValidationError(
                f'La habitación {habitacion.numero} admite entre 1 y {habitacion.capacidad} pasajero(s).'
            )

    # Se crea o actualiza cada pasajero.
    pasajeros_por_rut = {}
    for asignacion in asignaciones:
        for datos in asignacion['pasajeros']:
            pasajero, creado = Pasajero.objects.get_or_create(
                rut=datos['rut'],
                defaults={'nombre': datos['nombre']},
            )
            pasajero.nombre = datos['nombre']
            if datos.get('telefono'):
                pasajero.telefono = datos['telefono']
            if datos.get('correo'):
                pasajero.correo = datos['correo']
            pasajero.save()
            pasajeros_por_rut[datos['rut']] = pasajero

    responsable, creado = Responsable.objects.get_or_create(pasajero=pasajeros_por_rut[rut_responsable])

    # Las fechas son provisionales: se fijan de verdad en el check-in.
    ahora = timezone.now()
    hospedaje = Hospedaje.objects.create(
        fecha_ingreso=ahora,
        fecha_salida=ahora + timedelta(days=dias_estadia),
        dias_estadia=dias_estadia,
        costo_total=calcular_costo(len(ruts), dias_estadia),
        responsable=responsable,
        registrada_por=recepcionista,
    )

    # Un detalle por habitación, y la habitación queda ocupada.
    for asignacion in asignaciones:
        habitacion = habitaciones_por_id[asignacion['habitacion_id']]
        detalle = DetalleHospedaje.objects.create(hospedaje=hospedaje, habitacion=habitacion)
        for datos in asignacion['pasajeros']:
            detalle.pasajeros.add(pasajeros_por_rut[datos['rut']])
        habitacion.estado = Habitacion.Disponibilidad.OCUPADA
        habitacion.save()

    return hospedaje


# Crea un documento de consentimiento para cada pasajero del hospedaje que aún no tenga uno.
@transaction.atomic
def generar_consentimientos(hospedaje):
    pasajeros = Pasajero.objects.filter(detalles__hospedaje=hospedaje).distinct()

    for pasajero in pasajeros:
        if pasajero.documento is None:
            pasajero.documento = DocumentoConsentimiento.objects.create()
            pasajero.save()

    return pasajeros


# Registra el pago del hospedaje y hace el check-in fijando las fechas de ingreso y salida.
@transaction.atomic
def registrar_pago_y_checkin(hospedaje, recepcionista):
    # Se vuelve a leer el hospedaje bloqueándolo, para ver su estado real.
    hospedaje = Hospedaje.objects.select_for_update().get(pk=hospedaje.pk)

    if hospedaje.estado != Hospedaje.Estado.ACTIVA:
        raise ValidationError('El hospedaje no está activo.')

    if hospedaje.pago is not None:
        raise ValidationError('El hospedaje ya tiene un pago registrado.')

    pasajeros = Pasajero.objects.filter(detalles__hospedaje=hospedaje).distinct()
    for pasajero in pasajeros:
        if pasajero.documento is None:
            raise ValidationError('Todos los pasajeros deben tener su consentimiento generado.')

    pago = Pago.objects.create(monto=hospedaje.costo_total)

    hospedaje.pago = pago
    hospedaje.fecha_ingreso = timezone.now()
    hospedaje.fecha_salida = hospedaje.fecha_ingreso + timedelta(days=hospedaje.dias_estadia)
    hospedaje.save()

    return hospedaje


# Anula un hospedaje sin pago (RN11) y deja sus habitaciones vacantes.
@transaction.atomic
def anular_hospedaje(hospedaje):
    hospedaje = Hospedaje.objects.select_for_update().get(pk=hospedaje.pk)

    if hospedaje.pago is not None:
        raise ValidationError('No se puede anular un hospedaje que ya tiene pago.')

    if hospedaje.estado != Hospedaje.Estado.ACTIVA:
        raise ValidationError('Solo se puede anular un hospedaje activo.')

    hospedaje.eliminada = True
    hospedaje.estado = Hospedaje.Estado.ANULADA
    hospedaje.save()

    for detalle in hospedaje.detalles.all():
        habitacion = detalle.habitacion
        habitacion.estado = Habitacion.Disponibilidad.VACANTE
        habitacion.save()

    return hospedaje
