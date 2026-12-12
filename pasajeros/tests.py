from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from habitaciones.models import Habitacion
from hospedaje.models import DetalleHospedaje, Hospedaje
from pagos.models import Pago
from usuarios.models import Usuario

from .models import Pasajero, Responsable


class PasajerosVistasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user(
            'gerente', nombre='Gerente', rol=Usuario.Rol.GERENTE
        )
        cls.recepcionista = Usuario.objects.create_user(
            'recepcion', nombre='Recepción', rol=Usuario.Rol.RECEPCIONISTA
        )
        cls.ana = Pasajero.objects.create(rut='11111111-1', nombre='Ana Pérez')
        cls.luis = Pasajero.objects.create(rut='22222222-2', nombre='Luis Soto')
        cls.sin_estadias = Pasajero.objects.create(rut='33333333-3', nombre='Carla Rojas')

        cls.hab_pagada = Habitacion.objects.create(
            numero=101, capacidad=2, orientacion='MAR', estado='OCUPADA', registrada_por=cls.gerente
        )
        cls.hab_pendiente = Habitacion.objects.create(
            numero=102, capacidad=1, orientacion='CERRO', estado='OCUPADA', registrada_por=cls.gerente
        )

        ahora = timezone.now()
        # Hospedaje con check-in (pagado): Ana es responsable y Luis acompañante.
        cls.pagado = Hospedaje.objects.create(
            fecha_ingreso=ahora, fecha_salida=ahora + timedelta(days=2), dias_estadia=2,
            costo_total=80000, responsable=Responsable.objects.create(pasajero=cls.ana),
            registrada_por=cls.recepcionista, pago=Pago.objects.create(monto=80000),
        )
        detalle = DetalleHospedaje.objects.create(hospedaje=cls.pagado, habitacion=cls.hab_pagada)
        detalle.pasajeros.add(cls.ana, cls.luis)

        # Hospedaje anulado (histórico): solo Luis.
        cls.anulado = Hospedaje.objects.create(
            fecha_ingreso=ahora, fecha_salida=ahora + timedelta(days=1), dias_estadia=1,
            costo_total=20000, responsable=Responsable.objects.create(pasajero=cls.luis),
            registrada_por=cls.recepcionista, estado='ANULADA', eliminada=True,
        )
        detalle = DetalleHospedaje.objects.create(hospedaje=cls.anulado, habitacion=cls.hab_pendiente)
        detalle.pasajeros.add(cls.luis)

        cls.url_hospedados = reverse('pasajeros:hospedados')
        cls.url_lista = reverse('pasajeros:lista')
        cls.url_detalle_ana = reverse('pasajeros:detalle', args=[cls.ana.rut])

    def test_sin_sesion_redirige_al_login(self):
        for url in (self.url_hospedados, self.url_lista, self.url_detalle_ana):
            respuesta = self.client.get(url)
            self.assertEqual(respuesta.status_code, 302)
            self.assertIn(reverse('login'), respuesta.url)

    def test_gerente_y_recepcionista_pueden_consultar(self):
        for usuario in (self.gerente, self.recepcionista):
            self.client.force_login(usuario)
            for url in (self.url_hospedados, self.url_lista, self.url_detalle_ana):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_hospedados_solo_incluye_hospedajes_activos_y_pagados(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(self.url_hospedados)
        hospedados = [f['pasajero'].rut for f in respuesta.context['hospedados']]
        self.assertEqual(sorted(hospedados), [self.ana.rut, self.luis.rut])
        self.assertEqual(respuesta.context['habitaciones_ocupadas'], 1)

    def test_lista_marca_hospedados_y_cuenta_estadias(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.get(self.url_lista)
        pasajeros = {p.rut: p for p in respuesta.context['pasajeros']}
        self.assertTrue(pasajeros[self.ana.rut].hospedado)
        self.assertFalse(pasajeros[self.sin_estadias.rut].hospedado)
        self.assertEqual(pasajeros[self.luis.rut].total_estadias, 1)  # el anulado no cuenta
        self.assertEqual(pasajeros[self.sin_estadias.rut].total_estadias, 0)

    def test_lista_enlaza_al_ultimo_hospedaje(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(self.url_lista)
        self.assertContains(
            respuesta, reverse('hospedaje:detalle', args=[self.pagado.pk])
        )

    def test_detalle_muestra_historial_del_pasajero(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(reverse('pasajeros:detalle', args=[self.luis.rut]))
        estados = sorted(f['estado'] for f in respuesta.context['historial'])
        self.assertEqual(estados, ['ACTIVA', 'ANULADA'])
        self.assertEqual(respuesta.context['total_estadias'], 1)
        self.assertEqual(respuesta.context['veces_responsable'], 0)
        self.assertContains(respuesta, 'Acompañante de Ana Pérez')

    def test_detalle_historial_enlaza_a_cada_hospedaje(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(self.url_detalle_ana)
        self.assertContains(
            respuesta, reverse('hospedaje:detalle', args=[self.pagado.pk])
        )
        self.assertContains(respuesta, 'Ver hospedaje')

    def test_detalle_de_rut_inexistente_responde_404(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(reverse('pasajeros:detalle', args=['99999999-9']))
        self.assertEqual(respuesta.status_code, 404)

    def test_detalle_muestra_quien_hizo_el_checkout(self):
        from hospedaje.services import finalizar_hospedaje

        finalizar_hospedaje(self.pagado.pk, usuario=self.recepcionista)
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(self.url_detalle_ana)
        self.assertContains(respuesta, 'por Recepción')
