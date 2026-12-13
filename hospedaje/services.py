"""Servicios de negocio del hospedaje.

Las reglas viven aquí y no en las vistas ni en los modelos.
"""

from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from transbank.common.integration_api_keys import IntegrationApiKeys
from transbank.common.integration_commerce_codes import IntegrationCommerceCodes
from transbank.webpay.webpay_plus.transaction import Transaction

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


LARGO_MAXIMO_TELEFONO = 20


# Normaliza y valida los datos de la solicitud sin guardar nada.
# asignaciones = [{'habitacion_id': 1, 'pasajeros': [{'rut': ..., 'nombre': ..., 'telefono': ..., 'correo': ...}]}]
# Devuelve (asignaciones normalizadas, rut del responsable normalizado).
def _normalizar_solicitud(dias_estadia, asignaciones, rut_responsable):
    if dias_estadia < 1:
        raise ValidationError('Los días de estadía deben ser al menos 1.')
    if dias_estadia > settings.MAX_DIAS_ESTADIA:
        raise ValidationError(
            f'Los días de estadía no pueden superar {settings.MAX_DIAS_ESTADIA}.'
        )

    if not asignaciones:
        raise ValidationError('Debe asignar al menos una habitación.')

    rut_responsable = normalizar_y_validar_rut(rut_responsable)

    ruts = []
    ids_habitaciones = []
    normalizadas = []
    for asignacion in asignaciones:
        ids_habitaciones.append(asignacion['habitacion_id'])
        pasajeros = []
        for datos in asignacion['pasajeros']:
            rut = normalizar_y_validar_rut(datos.get('rut', ''))
            nombre = (datos.get('nombre') or '').strip()
            telefono = (datos.get('telefono') or '').strip()
            correo = (datos.get('correo') or '').strip()

            if rut in ruts:
                raise ValidationError('Un pasajero no puede repetirse en el hospedaje.')
            if not nombre:
                raise ValidationError('Todos los pasajeros deben tener nombre.')
            if len(telefono) > LARGO_MAXIMO_TELEFONO:
                raise ValidationError(f'El teléfono de {nombre} es demasiado largo.')
            if correo:
                try:
                    validate_email(correo)
                except ValidationError:
                    raise ValidationError(f'El correo de {nombre} no es válido.')

            ruts.append(rut)
            pasajeros.append({'rut': rut, 'nombre': nombre, 'telefono': telefono, 'correo': correo})
        normalizadas.append({'habitacion_id': asignacion['habitacion_id'], 'pasajeros': pasajeros})

    if len(ids_habitaciones) != len(set(ids_habitaciones)):
        raise ValidationError('Una habitación no puede asignarse dos veces.')

    # RN07: el responsable debe ser uno de los pasajeros.
    if rut_responsable not in ruts:
        raise ValidationError('El responsable debe estar entre los pasajeros del hospedaje.')

    return normalizadas, rut_responsable


# Impide registrar a un pasajero que sigue hospedado (hospedaje activo, pagado y no eliminado).
def _verificar_pasajeros_no_hospedados(asignaciones):
    ruts = [datos['rut'] for asignacion in asignaciones for datos in asignacion['pasajeros']]
    ocupados = list(
        Pasajero.objects.filter(
            rut__in=ruts,
            detalles__hospedaje__estado=Hospedaje.Estado.ACTIVA,
            detalles__hospedaje__eliminada=False,
            detalles__hospedaje__pago__isnull=False,
        )
        .values_list('rut', 'nombre')
        .distinct()
    )
    if ocupados:
        detalle = ', '.join(f'{nombre} ({rut})' for rut, nombre in ocupados)
        raise ValidationError(
            'No se puede hospedar a un pasajero que ya está hospedado: '
            f'{detalle}. Registra su check-out antes de volver a hospedarlo.'
        )


# Revisa que cada habitación exista, esté vacante y no supere su capacidad. Devuelve {id: Habitacion}.
def _verificar_habitaciones(consulta, asignaciones):
    ids_habitaciones = [a['habitacion_id'] for a in asignaciones]
    habitaciones_por_id = {
        h.id: h for h in consulta.filter(id__in=ids_habitaciones, eliminada=False)
    }

    if len(habitaciones_por_id) != len(ids_habitaciones):
        raise ValidationError('Alguna habitación no existe o fue eliminada.')

    for asignacion in asignaciones:
        habitacion = habitaciones_por_id[asignacion['habitacion_id']]
        if habitacion.estado != Habitacion.Disponibilidad.VACANTE:
            raise ValidationError(f'La habitación {habitacion.numero} ya no está vacante.')
        if len(asignacion['pasajeros']) < 1 or len(asignacion['pasajeros']) > habitacion.capacidad:
            raise ValidationError(
                f'La habitación {habitacion.numero} admite entre 1 y {habitacion.capacidad} pasajero(s).'
            )

    return habitaciones_por_id


# Valida la solicitud completa antes de pasar al pago, sin guardar nada ni retener habitaciones.
def validar_solicitud(dias_estadia, asignaciones, rut_responsable):
    asignaciones, rut_responsable = _normalizar_solicitud(dias_estadia, asignaciones, rut_responsable)
    _verificar_pasajeros_no_hospedados(asignaciones)
    _verificar_habitaciones(Habitacion.objects.all(), asignaciones)
    return asignaciones, rut_responsable


# Registra un hospedaje con sus habitaciones y pasajeros, y deja las habitaciones ocupadas.
@transaction.atomic
def registrar_hospedaje(recepcionista, dias_estadia, asignaciones, rut_responsable):
    asignaciones, rut_responsable = _normalizar_solicitud(dias_estadia, asignaciones, rut_responsable)

    # Se vuelve a validar aquí: la solicitud pudo quedar esperando el pago y el pasajero
    # pudo haberse hospedado mientras tanto.
    _verificar_pasajeros_no_hospedados(asignaciones)

    # Se bloquean las habitaciones para que nadie más las tome al mismo tiempo.
    habitaciones_por_id = _verificar_habitaciones(Habitacion.objects.select_for_update(), asignaciones)

    # RN06: se recupera o se crea cada pasajero, actualizando sus datos de contacto.
    pasajeros_por_rut = {}
    for asignacion in asignaciones:
        for datos in asignacion['pasajeros']:
            pasajero, creado = Pasajero.objects.get_or_create(
                rut=datos['rut'],
                defaults={'nombre': datos['nombre']},
            )
            pasajero.nombre = datos['nombre']
            if datos['telefono']:
                pasajero.telefono = datos['telefono']
            if datos['correo']:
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
        costo_total=calcular_costo(len(pasajeros_por_rut), dias_estadia),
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
def registrar_pago_y_checkin(hospedaje, recepcionista, medio=Pago.Medio.EFECTIVO):
    # Se vuelve a leer el hospedaje bloqueándolo, para ver su estado real.
    hospedaje = Hospedaje.objects.select_for_update().get(pk=hospedaje.pk)

    if hospedaje.estado != Hospedaje.Estado.ACTIVA:
        raise ValidationError('El hospedaje no está activo.')

    if hospedaje.pago is not None:
        raise ValidationError('El hospedaje ya tiene un pago registrado.')

    if medio not in Pago.Medio.values:
        raise ValidationError('El medio de pago no es válido.')

    pasajeros = Pasajero.objects.filter(detalles__hospedaje=hospedaje).distinct()
    for pasajero in pasajeros:
        if pasajero.documento is None:
            raise ValidationError('Todos los pasajeros deben tener su consentimiento generado.')

    # El monto sale del costo guardado en el servidor, nunca de lo que envía el formulario.
    pago = Pago.objects.create(monto=hospedaje.costo_total, medio=medio)

    hospedaje.pago = pago
    hospedaje.fecha_ingreso = timezone.now()
    hospedaje.fecha_salida = hospedaje.fecha_ingreso + timedelta(days=hospedaje.dias_estadia)
    hospedaje.save()

    return hospedaje


# RN08 y RN09: el hospedaje solo se guarda si se paga en el momento.
# Registra el hospedaje, genera los consentimientos, registra el pago y hace el check-in en una
# sola transacción: si algo falla, no queda nada guardado y las habitaciones siguen vacantes.
@transaction.atomic
def concretar_hospedaje(recepcionista, dias_estadia, asignaciones, rut_responsable, medio):
    hospedaje = registrar_hospedaje(recepcionista, dias_estadia, asignaciones, rut_responsable)
    generar_consentimientos(hospedaje)
    return registrar_pago_y_checkin(hospedaje, recepcionista, medio)


# Finaliza un hospedaje activo (check-out) y deja sus habitaciones vacantes.
# ``usuario`` es quien hace el check-out manual; queda nulo si es automático (RN10).
@transaction.atomic
def finalizar_hospedaje(hospedaje_id, usuario=None):
    hospedaje = Hospedaje.objects.select_for_update().get(pk=hospedaje_id, eliminada=False)

    if hospedaje.estado != Hospedaje.Estado.ACTIVA:
        raise ValidationError('Solo se pueden finalizar hospedajes activos.')

    hospedaje.estado = Hospedaje.Estado.FINALIZADA
    hospedaje.finalizada_por = usuario
    hospedaje.fecha_finalizacion = timezone.now()
    hospedaje.save(update_fields=['estado', 'finalizada_por', 'fecha_finalizacion'])

    Habitacion.objects.filter(detalles__hospedaje=hospedaje).update(
        estado=Habitacion.Disponibilidad.VACANTE
    )

    return hospedaje


def _transaccion_webpay():
    return Transaction.build_for_integration(
        IntegrationCommerceCodes.WEBPAY_PLUS,
        IntegrationApiKeys.WEBPAY,
    )


def iniciar_pago_webpay(monto, return_url):
    """Crea una transacción en Webpay Plus (ambiente de integración) y devuelve token y url."""
    buy_order = f'ELA-{uuid4().hex[:20]}'
    session_id = uuid4().hex
    return _transaccion_webpay().create(
        buy_order=buy_order,
        session_id=session_id,
        amount=monto,
        return_url=return_url,
    )


def confirmar_pago_webpay(token_ws):
    """Confirma (commit) una transacción en Webpay Plus usando el token de retorno."""
    return _transaccion_webpay().commit(token=token_ws)


# RN10: check-out automático. Finaliza los hospedajes activos y pagados cuya fecha de salida ya
# pasó, y deja sus habitaciones vacantes. Devuelve los ids de los hospedajes finalizados.
def ejecutar_checkout(ahora=None):
    ahora = ahora or timezone.now()
    vencidos = Hospedaje.objects.filter(
        estado=Hospedaje.Estado.ACTIVA,
        eliminada=False,
        pago__isnull=False,
        fecha_salida__lte=ahora,
    ).values_list('pk', flat=True)

    finalizados = []
    for hospedaje_id in list(vencidos):
        try:
            finalizar_hospedaje(hospedaje_id)
        except (Hospedaje.DoesNotExist, ValidationError):
            # Otro proceso lo finalizó entre la consulta y el bloqueo: no hay nada que hacer.
            continue
        finalizados.append(hospedaje_id)
    return finalizados
