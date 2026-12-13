from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from habitaciones.models import Habitacion
from pagos.models import Pago
from pasajeros.models import Pasajero, Responsable
from usuarios.models import Usuario

from .forms import SolicitudHospedajeForm
from .middleware import CLAVE_CACHE
from .models import Hospedaje
from .services import concretar_hospedaje, ejecutar_checkout, validar_solicitud
from .views import SESION_SOLICITUD


class PagoYCheckinTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user('gerente', nombre='Gerente', rol=Usuario.Rol.GERENTE)
        cls.recepcionista = Usuario.objects.create_user(
            'recepcion', nombre='Recepción', rol=Usuario.Rol.RECEPCIONISTA
        )
        cls.habitacion = Habitacion.objects.create(
            numero=201, capacidad=2, orientacion='MAR', registrada_por=cls.gerente
        )
        cls.url_registrar = reverse('hospedaje:registrar')
        cls.url_pago = reverse('hospedaje:pago')
        cls.url_consentimientos = reverse('hospedaje:consentimientos')

    def setUp(self):
        self.client.force_login(self.recepcionista)

    def enviar_paso_2(self, **cambios):
        datos = {
            'paso': '2', 'cantidad_pasajeros': 2, 'dias_estadia': 3, 'responsable': '0',
            'rut_0': '11.111.111-1', 'nombre_0': 'Ana Pérez', 'telefono_0': '+56911111111',
            'correo_0': 'ana@correo.cl', 'habitacion_0': self.habitacion.pk,
            'rut_1': '22222222-2', 'nombre_1': 'Luis Soto', 'telefono_1': '', 'correo_1': '',
            'habitacion_1': self.habitacion.pk,
            **cambios,
        }
        return self.client.post(self.url_registrar, datos)

    def pagar(self, generar_consentimientos=True, **cambios):
        if generar_consentimientos:
            self.client.get(self.url_consentimientos)
        datos = {
            'accion': 'pagar', 'medio': 'EFECTIVO', 'acepta_precio': 'on', 'consentimiento_firmado': 'on',
            **cambios,
        }
        return self.client.post(self.url_pago, datos)

    def test_paso_2_no_guarda_nada_y_lleva_al_pago(self):
        respuesta = self.enviar_paso_2()
        self.assertRedirects(respuesta, self.url_pago)
        self.assertFalse(Hospedaje.objects.exists())
        self.assertFalse(Pasajero.objects.exists())
        self.habitacion.refresh_from_db()
        self.assertTrue(self.habitacion.esta_vacante())
        self.assertEqual(self.client.session[SESION_SOLICITUD]['rut_responsable'], '11111111-1')

    def test_pantalla_de_pago_muestra_el_total(self):
        self.enviar_paso_2()
        respuesta = self.client.get(self.url_pago)
        self.assertEqual(respuesta.context['costo_total'], 2 * 3 * 20000)
        self.assertContains(respuesta, '$120.000')

    def test_pagar_registra_hospedaje_pago_consentimientos_y_checkin(self):
        self.enviar_paso_2()
        respuesta = self.pagar(monto='1')  # un monto enviado por el cliente se ignora
        hospedaje = Hospedaje.objects.get()
        self.assertRedirects(respuesta, reverse('hospedaje:detalle', args=[hospedaje.pk]))
        self.assertEqual(hospedaje.estado, Hospedaje.Estado.ACTIVA)
        self.assertEqual(hospedaje.pago.monto, 120000)
        self.assertEqual(hospedaje.pago.medio, Pago.Medio.EFECTIVO)
        self.assertEqual(hospedaje.responsable.pasajero_id, '11111111-1')
        self.assertEqual(Pasajero.objects.filter(documento__isnull=False).count(), 2)
        self.assertEqual(Pasajero.objects.get(rut='11111111-1').correo, 'ana@correo.cl')
        self.habitacion.refresh_from_db()
        self.assertFalse(self.habitacion.esta_vacante())
        self.assertNotIn(SESION_SOLICITUD, self.client.session)

    def test_sin_aceptar_precio_ni_consentimiento_no_se_registra(self):
        self.enviar_paso_2()
        self.client.get(self.url_consentimientos)
        respuesta = self.client.post(self.url_pago, {'accion': 'pagar', 'medio': 'EFECTIVO'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.context['form'].errors)
        self.assertFalse(Hospedaje.objects.exists())

    def test_cliente_no_paga_anula_sin_guardar_nada(self):
        self.enviar_paso_2()
        respuesta = self.client.post(self.url_pago, {'accion': 'anular'}, follow=True)
        self.assertRedirects(respuesta, self.url_registrar)
        self.assertContains(respuesta, 'Hospedaje anulado')
        self.assertFalse(Hospedaje.objects.exists())
        self.assertFalse(Pago.objects.exists())
        self.assertNotIn(SESION_SOLICITUD, self.client.session)

    def test_sin_solicitud_en_curso_vuelve_al_registro(self):
        self.assertRedirects(self.client.get(self.url_pago), self.url_registrar)

    def test_habitacion_tomada_antes_de_pagar_no_registra_nada(self):
        self.enviar_paso_2()
        Habitacion.objects.filter(pk=self.habitacion.pk).update(estado='OCUPADA')
        respuesta = self.pagar()
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'ya no está vacante')
        self.assertFalse(Hospedaje.objects.exists())
        self.assertFalse(Pasajero.objects.exists())

    def test_paso_2_con_datos_invalidos_muestra_error(self):
        respuesta = self.enviar_paso_2(correo_0='no-es-correo')
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'El correo de Ana Pérez no es válido.')
        self.assertNotIn(SESION_SOLICITUD, self.client.session)

    def test_editar_desde_el_pago_recupera_los_datos(self):
        self.enviar_paso_2()
        respuesta = self.client.get(self.url_registrar + '?editar=1')
        self.assertEqual(respuesta.context['paso'], 2)
        self.assertEqual(respuesta.context['filas_pasajeros'][1]['nombre'], 'Luis Soto')

    def test_pasajero_ya_hospedado_no_se_puede_volver_a_hospedar(self):
        """Un pasajero con hospedaje activo no puede entrar en otro registro."""
        self.enviar_paso_2()
        self.pagar()

        respuesta = self.enviar_paso_2()
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'ya está hospedado')
        self.assertEqual(Hospedaje.objects.count(), 1)

    def test_servicio_no_permite_hospedar_a_un_pasajero_que_sigue_hospedado(self):
        """Aunque se salte la vista, el servicio rechaza al pasajero activo."""
        self.enviar_paso_2()
        self.pagar()
        asignaciones = [{
            'habitacion_id': self.habitacion.pk,
            'pasajeros': [{'rut': '11111111-1', 'nombre': 'Ana Pérez', 'telefono': '', 'correo': ''}],
        }]
        with self.assertRaises(ValidationError):
            concretar_hospedaje(self.recepcionista, 2, asignaciones, '11111111-1', Pago.Medio.EFECTIVO)
        self.assertEqual(Hospedaje.objects.count(), 1)

    def test_tras_el_checkout_el_pasajero_se_puede_volver_a_hospedar(self):
        self.enviar_paso_2()
        self.pagar()
        hospedaje = Hospedaje.objects.get()
        hospedaje.estado = Hospedaje.Estado.FINALIZADA
        hospedaje.save(update_fields=['estado'])
        Habitacion.objects.filter(pk=self.habitacion.pk).update(estado=Habitacion.Disponibilidad.VACANTE)

        respuesta = self.enviar_paso_2()
        self.assertRedirects(respuesta, self.url_pago)

    def test_pasajero_existente_se_reutiliza(self):
        Pasajero.objects.create(rut='22222222-2', nombre='Luis Soto', telefono='+56922222222')
        self.enviar_paso_2()
        self.pagar()
        self.assertEqual(Pasajero.objects.count(), 2)
        # Si no se ingresa un teléfono nuevo, se conserva el que ya tenía.
        self.assertEqual(Pasajero.objects.get(rut='22222222-2').telefono, '+56922222222')

    def test_no_se_puede_pagar_sin_generar_los_consentimientos(self):
        self.enviar_paso_2()
        respuesta = self.pagar(generar_consentimientos=False)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'debes generar e imprimir los consentimientos')
        self.assertFalse(Hospedaje.objects.exists())

    def test_consentimientos_se_generan_antes_del_pago_sin_guardar_nada(self):
        self.enviar_paso_2()
        respuesta = self.client.get(self.url_consentimientos)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(len(respuesta.context['documentos']), 2)
        for texto in ('Ana Pérez', '11111111-1', 'Luis Soto', '22222222-2', 'Se asigna al registrar el pago'):
            self.assertContains(respuesta, texto)
        self.assertFalse(Hospedaje.objects.exists())
        self.assertFalse(Pasajero.objects.exists())
        self.assertIsNotNone(self.client.get(self.url_pago).context['consentimientos_generados'])

    def test_editar_los_pasajeros_obliga_a_generar_de_nuevo_los_consentimientos(self):
        self.enviar_paso_2()
        self.client.get(self.url_consentimientos)
        self.enviar_paso_2(nombre_1='Luis Soto Díaz')
        self.assertIsNone(self.client.get(self.url_pago).context['consentimientos_generados'])

    def test_consentimientos_sin_solicitud_vuelve_al_registro(self):
        self.assertRedirects(self.client.get(self.url_consentimientos), self.url_registrar)

    def test_reimprimir_consentimientos_de_un_hospedaje_pagado(self):
        self.enviar_paso_2()
        self.pagar()
        hospedaje = Hospedaje.objects.get()
        respuesta = self.client.get(reverse('hospedaje:consentimientos_hospedaje', args=[hospedaje.pk]))
        folios = {d['folio'] for d in respuesta.context['documentos']}
        self.assertEqual(folios, set(Pasajero.objects.values_list('documento_id', flat=True)))
        self.assertNotContains(respuesta, 'Se asigna al registrar el pago')

    def test_hospedaje_sin_pago_no_tiene_consentimientos(self):
        hospedaje = Hospedaje.objects.create(
            fecha_ingreso='2026-12-01T12:00Z', fecha_salida='2026-12-02T12:00Z', dias_estadia=1,
            responsable=Responsable.objects.create(
                pasajero=Pasajero.objects.create(rut='11111111-1', nombre='Ana Pérez')
            ),
            registrada_por=self.recepcionista, estado='ANULADA', eliminada=True,
        )
        respuesta = self.client.get(reverse('hospedaje:consentimientos_hospedaje', args=[hospedaje.pk]))
        self.assertEqual(respuesta.status_code, 404)


class BuscarPasajeroTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.recepcionista = Usuario.objects.create_user(
            'recepcion', nombre='Recepción', rol=Usuario.Rol.RECEPCIONISTA
        )
        Pasajero.objects.create(rut='11111111-1', nombre='Ana Pérez', telefono='+569111', correo='ana@correo.cl')
        cls.url = reverse('hospedaje:buscar_pasajero')

    def setUp(self):
        self.client.force_login(self.recepcionista)

    def test_devuelve_los_datos_del_pasajero_existente(self):
        datos = self.client.get(self.url, {'rut': '11.111.111-1'}).json()
        self.assertTrue(datos['encontrado'])
        self.assertEqual(
            (datos['rut'], datos['nombre'], datos['telefono'], datos['correo'], datos['estadias']),
            ('11111111-1', 'Ana Pérez', '+569111', 'ana@correo.cl', 0),
        )

    def test_pasajero_nuevo_devuelve_rut_normalizado(self):
        datos = self.client.get(self.url, {'rut': '22.222.222-2'}).json()
        self.assertFalse(datos['encontrado'])
        self.assertEqual(datos['rut'], '22222222-2')

    def test_rut_invalido_responde_400(self):
        respuesta = self.client.get(self.url, {'rut': '11111111-2'})
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('dígito verificador', respuesta.json()['error'])

    def test_sin_sesion_no_responde_datos(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url, {'rut': '11111111-1'}).status_code, 302)


class FinalizarHospedajeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user('gerente', nombre='Gerente', rol=Usuario.Rol.GERENTE)
        cls.recepcionista = Usuario.objects.create_user(
            'recepcion', nombre='Recepción', rol=Usuario.Rol.RECEPCIONISTA
        )
        cls.habitacion = Habitacion.objects.create(
            numero=301, capacidad=2, orientacion='PARQUE', registrada_por=cls.gerente
        )

    def setUp(self):
        self.client.force_login(self.recepcionista)
        self.client.post(reverse('hospedaje:registrar'), {
            'paso': '2', 'cantidad_pasajeros': 1, 'dias_estadia': 2, 'responsable': '0',
            'rut_0': '11.111.111-1', 'nombre_0': 'Ana Pérez', 'telefono_0': '', 'correo_0': '',
            'habitacion_0': self.habitacion.pk,
        })
        self.client.get(reverse('hospedaje:consentimientos'))
        self.client.post(reverse('hospedaje:pago'), {
            'accion': 'pagar', 'medio': 'EFECTIVO', 'acepta_precio': 'on', 'consentimiento_firmado': 'on',
        })
        self.hospedaje = Hospedaje.objects.get()

    def test_finalizar_deja_hospedaje_finalizado_y_habitacion_vacante(self):
        self.habitacion.refresh_from_db()
        self.assertFalse(self.habitacion.esta_vacante())

        respuesta = self.client.post(reverse('hospedaje:finalizar', args=[self.hospedaje.pk]), follow=True)
        self.assertRedirects(respuesta, reverse('hospedaje:detalle', args=[self.hospedaje.pk]))
        self.assertContains(respuesta, 'Check-out realizado')
        self.assertNotContains(respuesta, 'Finalizar hospedaje (Check-out)')

        self.hospedaje.refresh_from_db()
        self.habitacion.refresh_from_db()
        self.assertEqual(self.hospedaje.estado, Hospedaje.Estado.FINALIZADA)
        self.assertTrue(self.habitacion.esta_vacante())

    def test_no_se_puede_finalizar_dos_veces(self):
        url = reverse('hospedaje:finalizar', args=[self.hospedaje.pk])
        self.client.post(url)
        respuesta = self.client.post(url, follow=True)
        self.assertContains(respuesta, 'Solo se pueden finalizar hospedajes activos.')

    def test_checkout_manual_registra_usuario_y_fecha(self):
        self.client.post(reverse('hospedaje:finalizar', args=[self.hospedaje.pk]))
        self.hospedaje.refresh_from_db()
        self.assertEqual(self.hospedaje.finalizada_por, self.recepcionista)
        self.assertIsNotNone(self.hospedaje.fecha_finalizacion)

    def test_detalle_muestra_quien_hizo_el_checkout(self):
        self.client.post(reverse('hospedaje:finalizar', args=[self.hospedaje.pk]))
        respuesta = self.client.get(
            reverse('hospedaje:detalle', args=[self.hospedaje.pk])
        )
        self.assertContains(respuesta, 'Check-out realizado')
        self.assertContains(respuesta, 'Recepción')

    def test_sin_sesion_redirige_a_login(self):
        self.client.logout()
        respuesta = self.client.post(reverse('hospedaje:finalizar', args=[self.hospedaje.pk]))
        self.assertEqual(respuesta.status_code, 302)


class CheckoutAutomaticoTests(TestCase):
    """RN10: al cumplirse la estadía el sistema hace el check-out solo."""

    # Mismo escenario que FinalizarHospedajeTests: un hospedaje pagado de 2 días en la habitación 301.
    setUpTestData = FinalizarHospedajeTests.__dict__['setUpTestData']
    setUp = FinalizarHospedajeTests.setUp

    def vencer_estadia(self):
        Hospedaje.objects.filter(pk=self.hospedaje.pk).update(
            fecha_ingreso=self.hospedaje.fecha_ingreso - timedelta(days=3),
            fecha_salida=self.hospedaje.fecha_salida - timedelta(days=3),
        )

    def assertFinalizado(self, finalizado):
        self.hospedaje.refresh_from_db()
        self.habitacion.refresh_from_db()
        estado = Hospedaje.Estado.FINALIZADA if finalizado else Hospedaje.Estado.ACTIVA
        self.assertEqual(self.hospedaje.estado, estado)
        self.assertEqual(self.habitacion.esta_vacante(), finalizado)

    def test_estadia_vigente_no_se_finaliza(self):
        self.assertEqual(ejecutar_checkout(), [])
        self.assertFinalizado(False)

    def test_estadia_cumplida_se_finaliza_y_libera_la_habitacion(self):
        self.vencer_estadia()
        self.assertEqual(ejecutar_checkout(), [self.hospedaje.pk])
        self.assertFinalizado(True)
        # Una segunda pasada no vuelve a tocarlo.
        self.assertEqual(ejecutar_checkout(), [])

    def test_se_finaliza_justo_al_cumplirse_el_plazo(self):
        self.assertEqual(ejecutar_checkout(ahora=self.hospedaje.fecha_salida), [self.hospedaje.pk])
        self.assertFinalizado(True)

    def test_hospedaje_anulado_no_se_toca(self):
        self.vencer_estadia()
        Hospedaje.objects.filter(pk=self.hospedaje.pk).update(estado=Hospedaje.Estado.ANULADA, eliminada=True)
        self.assertEqual(ejecutar_checkout(), [])

    def test_comando_de_gestion(self):
        self.vencer_estadia()
        salida = StringIO()
        call_command('ejecutar_checkout', stdout=salida)
        self.assertIn(f'N° {self.hospedaje.pk}', salida.getvalue())
        self.assertFinalizado(True)

    def test_checkout_automatico_no_asocia_usuario_y_lo_indica(self):
        self.vencer_estadia()
        ejecutar_checkout()
        self.hospedaje.refresh_from_db()
        self.assertIsNone(self.hospedaje.finalizada_por)
        self.assertIsNotNone(self.hospedaje.fecha_finalizacion)
        respuesta = self.client.get(
            reverse('hospedaje:detalle', args=[self.hospedaje.pk])
        )
        self.assertContains(respuesta, 'automáticamente por el sistema')
        self.assertContains(respuesta, 'Reloj del sistema')

    def test_navegar_con_sesion_hace_el_checkout_pendiente(self):
        self.vencer_estadia()
        cache.delete(CLAVE_CACHE)
        self.client.get(reverse('inicio'))
        self.assertFinalizado(True)


class WebpayDebitoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user('gerente', nombre='Gerente', rol=Usuario.Rol.GERENTE)
        cls.recepcionista = Usuario.objects.create_user(
            'recepcion', nombre='Recepción', rol=Usuario.Rol.RECEPCIONISTA
        )
        cls.habitacion = Habitacion.objects.create(
            numero=401, capacidad=2, orientacion='MAR', registrada_por=cls.gerente
        )

    def setUp(self):
        self.client.force_login(self.recepcionista)
        self.client.post(reverse('hospedaje:registrar'), {
            'paso': '2', 'cantidad_pasajeros': 1, 'dias_estadia': 2, 'responsable': '0',
            'rut_0': '11.111.111-1', 'nombre_0': 'Ana Pérez', 'telefono_0': '', 'correo_0': '',
            'habitacion_0': self.habitacion.pk,
        })
        self.client.get(reverse('hospedaje:consentimientos'))

    @patch('hospedaje.views.iniciar_pago_webpay')
    def test_debito_inicia_transaccion_y_redirige_a_webpay(self, mock_iniciar):
        mock_iniciar.return_value = {
            'token': 'tok-prueba-123',
            'url': 'https://webpay3gint.transbank.cl/webpayserver/initTransaction',
        }
        respuesta = self.client.post(reverse('hospedaje:pago'), {
            'accion': 'pagar', 'medio': 'DEBITO', 'acepta_precio': 'on', 'consentimiento_firmado': 'on',
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'tok-prueba-123')
        self.assertContains(respuesta, 'https://webpay3gint.transbank.cl/webpayserver/initTransaction')
        self.assertFalse(Hospedaje.objects.exists())
        mock_iniciar.assert_called_once()

    @patch('hospedaje.views.confirmar_pago_webpay')
    def test_retorno_autorizado_concreta_hospedaje_y_pago_debito(self, mock_confirmar):
        mock_confirmar.return_value = {'status': 'AUTHORIZED', 'response_code': 0}
        respuesta = self.client.post(
            reverse('hospedaje:webpay_retorno'),
            {'token_ws': 'tok-ok-123'},
        )
        hospedaje = Hospedaje.objects.get()
        self.assertRedirects(respuesta, reverse('hospedaje:detalle', args=[hospedaje.pk]))
        self.assertEqual(hospedaje.pago.medio, Pago.Medio.DEBITO)
        self.habitacion.refresh_from_db()
        self.assertFalse(self.habitacion.esta_vacante())
        self.assertNotIn(SESION_SOLICITUD, self.client.session)

    @patch('hospedaje.views.confirmar_pago_webpay')
    def test_retorno_rechazado_no_guarda_nada(self, mock_confirmar):
        mock_confirmar.return_value = {'status': 'FAILED', 'response_code': -1}
        respuesta = self.client.post(
            reverse('hospedaje:webpay_retorno'),
            {'token_ws': 'tok-fail-123'},
            follow=True,
        )
        self.assertRedirects(respuesta, reverse('hospedaje:pago'))
        self.assertContains(respuesta, 'rechazado por Webpay')
        self.assertFalse(Hospedaje.objects.exists())
        self.habitacion.refresh_from_db()
        self.assertTrue(self.habitacion.esta_vacante())

    def test_retorno_anulado_con_tbk_token_no_guarda_nada(self):
        respuesta = self.client.post(
            reverse('hospedaje:webpay_retorno'),
            {'TBK_TOKEN': 'tok-anulado'},
            follow=True,
        )
        self.assertRedirects(respuesta, reverse('hospedaje:pago'))
        self.assertContains(respuesta, 'pago en Webpay fue anulado')
        self.assertFalse(Hospedaje.objects.exists())


class LimiteDiasEstadiaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user('gerente_limite', nombre='Gerente', rol=Usuario.Rol.GERENTE)
        cls.habitacion = Habitacion.objects.create(
            numero=301, capacidad=2, orientacion='MAR', registrada_por=cls.gerente
        )

    def solicitud(self, dias):
        return {
            'dias_estadia': dias,
            'asignaciones': [{
                'habitacion_id': self.habitacion.pk,
                'pasajeros': [{'rut': '11.111.111-1', 'nombre': 'Ana Perez'}],
            }],
            'rut_responsable': '11.111.111-1',
        }

    def test_formulario_acepta_hasta_30_dias(self):
        form = SolicitudHospedajeForm(data={'cantidad_pasajeros': 1, 'dias_estadia': 30})
        self.assertTrue(form.is_valid())

    def test_formulario_rechaza_mas_de_30_dias(self):
        form = SolicitudHospedajeForm(data={'cantidad_pasajeros': 1, 'dias_estadia': 31})
        self.assertFalse(form.is_valid())
        self.assertIn('dias_estadia', form.errors)

    def test_servicio_rechaza_mas_de_30_dias(self):
        with self.assertRaisesMessage(ValidationError, 'no pueden superar 30'):
            validar_solicitud(**self.solicitud(31))
