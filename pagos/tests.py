from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from habitaciones.models import Habitacion
from hospedaje.models import DetalleHospedaje, Hospedaje
from pasajeros.models import Pasajero, Responsable
from usuarios.models import Usuario

from .models import Pago
from .templatetags.dinero import clp


class HistorialPagosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user('gerente', nombre='Gerente', rol=Usuario.Rol.GERENTE)
        cls.recepcionista = Usuario.objects.create_user(
            'recepcion', nombre='Recepción', rol=Usuario.Rol.RECEPCIONISTA
        )
        cls.pago_ana = cls.crear_hospedaje_pagado('11111111-1', 'Ana Pérez', 101, 40000, Pago.Medio.EFECTIVO)
        cls.pago_luis = cls.crear_hospedaje_pagado('22222222-2', 'Luis Soto', 102, 60000, Pago.Medio.CREDITO)
        # Un pago antiguo para probar el filtro por fechas.
        Pago.objects.filter(pk=cls.pago_luis.pk).update(fecha_hora=timezone.now() - timedelta(days=10))
        cls.url = reverse('pagos:historial')

    @classmethod
    def crear_hospedaje_pagado(cls, rut, nombre, numero, monto, medio):
        pasajero = Pasajero.objects.create(rut=rut, nombre=nombre)
        habitacion = Habitacion.objects.create(
            numero=numero, capacidad=1, orientacion='PARQUE', estado='OCUPADA', registrada_por=cls.gerente
        )
        pago = Pago.objects.create(monto=monto, medio=medio)
        ahora = timezone.now()
        hospedaje = Hospedaje.objects.create(
            fecha_ingreso=ahora, fecha_salida=ahora + timedelta(days=1), dias_estadia=1, costo_total=monto,
            responsable=Responsable.objects.create(pasajero=pasajero),
            registrada_por=cls.recepcionista, pago=pago,
        )
        DetalleHospedaje.objects.create(hospedaje=hospedaje, habitacion=habitacion).pasajeros.add(pasajero)
        return pago

    def pagos_listados(self, **filtros):
        respuesta = self.client.get(self.url, filtros)
        return respuesta, {p.pk for p in respuesta.context['pagos']}

    def test_sin_sesion_redirige_al_login(self):
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn(reverse('login'), respuesta.url)

    def test_gerente_y_recepcionista_ven_el_historial_con_totales(self):
        for usuario in (self.gerente, self.recepcionista):
            self.client.force_login(usuario)
            respuesta, pagos = self.pagos_listados()
            self.assertEqual(pagos, {self.pago_ana.pk, self.pago_luis.pk})
            self.assertEqual(respuesta.context['total_recaudado'], 100000)
            self.assertEqual(respuesta.context['promedio'], 50000)
            self.assertEqual(respuesta.context['recaudado_hoy'], 40000)
            self.assertContains(respuesta, '$100.000')

    def test_filtra_por_medio_de_pago(self):
        self.client.force_login(self.gerente)
        respuesta, pagos = self.pagos_listados(medio='CREDITO')
        self.assertEqual(pagos, {self.pago_luis.pk})
        self.assertEqual(respuesta.context['total_recaudado'], 60000)

    def test_busca_por_rut_o_nombre_del_responsable(self):
        self.client.force_login(self.gerente)
        self.assertEqual(self.pagos_listados(q='11.111.111')[1], {self.pago_ana.pk})
        self.assertEqual(self.pagos_listados(q='soto')[1], {self.pago_luis.pk})

    def test_filtra_por_rango_de_fechas(self):
        self.client.force_login(self.gerente)
        hoy = timezone.localdate()
        self.assertEqual(self.pagos_listados(desde=hoy.isoformat())[1], {self.pago_ana.pk})
        hace_una_semana = (hoy - timedelta(days=7)).isoformat()
        self.assertEqual(self.pagos_listados(hasta=hace_una_semana)[1], {self.pago_luis.pk})

    def test_rango_de_fechas_invertido_muestra_error(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.get(self.url, {'desde': '2026-12-10', 'hasta': '2026-12-01'})
        self.assertContains(respuesta, 'La fecha final debe ser posterior a la inicial.')

    def test_formato_clp(self):
        self.assertEqual(clp(1234567), '$1.234.567')
        self.assertEqual(clp(None), '')
