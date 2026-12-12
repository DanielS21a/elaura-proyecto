from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from usuarios.models import Usuario

from . import services
from .models import Habitacion


class HabitacionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user(
            'gerente', nombre='Gerente', rol=Usuario.Rol.GERENTE
        )
        cls.recepcionista = Usuario.objects.create_user(
            'recepcion', nombre='Recepción', rol=Usuario.Rol.RECEPCIONISTA
        )
        cls.url_lista = reverse('habitaciones:lista')
        cls.url_registrar = reverse('habitaciones:registrar')
        cls.datos = {'numero': 101, 'capacidad': 2, 'orientacion': 'MAR'}

    def crear(self, **cambios):
        datos = {**self.datos, 'registrada_por': self.gerente, **cambios}
        return Habitacion.objects.create(**datos)

    def test_gerente_registra_habitacion(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.post(self.url_registrar, self.datos, follow=True)
        self.assertRedirects(respuesta, self.url_lista)
        self.assertContains(respuesta, 'La habitación 101 se registró correctamente.')
        habitacion = Habitacion.objects.get()
        self.assertEqual(
            (habitacion.numero, habitacion.capacidad, habitacion.orientacion),
            (101, 2, 'MAR'),
        )
        self.assertTrue(habitacion.esta_vacante())
        self.assertFalse(habitacion.eliminada)
        self.assertEqual(habitacion.registrada_por, self.gerente)

    def test_guardar_y_agregar_vuelve_al_formulario(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.post(
            self.url_registrar, {**self.datos, 'guardar_y_agregar': '1'}
        )
        self.assertRedirects(respuesta, self.url_registrar)

    def test_no_acepta_campos_ajenos_al_formulario(self):
        self.client.force_login(self.gerente)
        self.client.post(
            self.url_registrar,
            {**self.datos, 'estado': 'OCUPADA', 'registrada_por': self.recepcionista.pk},
        )
        habitacion = Habitacion.objects.get()
        self.assertTrue(habitacion.esta_vacante())
        self.assertEqual(habitacion.registrada_por, self.gerente)

    def test_rechaza_datos_invalidos(self):
        self.client.force_login(self.gerente)
        casos = [
            ('numero', ''), ('numero', 0), ('numero', -1), ('numero', 'abc'),
            ('numero', 99999999999), ('capacidad', ''), ('capacidad', 0),
            ('capacidad', 6), ('capacidad', 40000), ('orientacion', ''), ('orientacion', 'LAGO'),
        ]
        for campo, valor in casos:
            with self.subTest(campo=campo, valor=valor):
                respuesta = self.client.post(
                    self.url_registrar, {**self.datos, campo: valor}
                )
                self.assertEqual(respuesta.status_code, 200)
                self.assertIn(campo, respuesta.context['form'].errors)
        self.assertFalse(Habitacion.objects.exists())

    def test_rechaza_numero_duplicado(self):
        self.crear()
        self.client.force_login(self.gerente)
        respuesta = self.client.post(self.url_registrar, self.datos)
        self.assertContains(respuesta, 'Ya existe una habitación con este número.')
        self.assertEqual(Habitacion.objects.count(), 1)

    def test_permite_reutilizar_numero_de_habitacion_eliminada(self):
        self.crear(eliminada=True)
        services.registrar_habitacion(self.gerente, **self.datos)
        self.assertEqual(Habitacion.objects.filter(numero=101).count(), 2)

    def test_restricciones_de_base_de_datos(self):
        self.crear()
        for cambios in ({}, {'numero': 102, 'capacidad': 0}):
            with self.subTest(cambios), self.assertRaises(IntegrityError):
                with transaction.atomic():
                    self.crear(**cambios)

    def test_recepcionista_consulta_pero_no_registra(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(self.url_lista)
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotContains(respuesta, self.url_registrar)
        self.assertEqual(self.client.get(self.url_registrar).status_code, 403)
        self.assertEqual(
            self.client.post(self.url_registrar, self.datos).status_code, 403
        )
        self.assertFalse(Habitacion.objects.exists())

    def test_sin_sesion_redirige_al_login(self):
        for url in (self.url_lista, self.url_registrar, reverse('inicio')):
            with self.subTest(url=url):
                self.assertRedirects(
                    self.client.get(url), f'{reverse("login")}?next={url}'
                )

    def test_lista_oculta_eliminadas(self):
        self.crear(numero=777, eliminada=True)
        self.crear(numero=205, estado='OCUPADA')
        self.client.force_login(self.gerente)
        respuesta = self.client.get(self.url_lista)
        self.assertEqual([h.numero for h in respuesta.context['habitaciones']], [205])
        self.assertEqual(respuesta.context['ocupadas'], 1)
        self.assertEqual(respuesta.context['vacantes'], 0)

    # Modificación (RF02 / HU05)

    def test_gerente_modifica_habitacion(self):
        habitacion = self.crear()
        url = reverse('habitaciones:editar', args=[habitacion.pk])
        self.client.force_login(self.gerente)
        self.assertContains(self.client.get(url), 'value="101"')
        respuesta = self.client.post(
            url, {'numero': 102, 'capacidad': 4, 'orientacion': 'CERRO'}, follow=True
        )
        self.assertRedirects(respuesta, self.url_lista)
        self.assertContains(respuesta, 'La habitación 102 se modificó correctamente.')
        habitacion.refresh_from_db()
        self.assertEqual(
            (habitacion.numero, habitacion.capacidad, habitacion.orientacion),
            (102, 4, 'CERRO'),
        )
        self.assertEqual(habitacion.registrada_por, self.gerente)

    def test_modificar_conserva_el_mismo_numero(self):
        habitacion = self.crear()
        self.client.force_login(self.gerente)
        respuesta = self.client.post(
            reverse('habitaciones:editar', args=[habitacion.pk]),
            {**self.datos, 'capacidad': 3},
        )
        self.assertRedirects(respuesta, self.url_lista)
        habitacion.refresh_from_db()
        self.assertEqual(habitacion.capacidad, 3)

    def test_modificar_rechaza_numero_de_otra_habitacion(self):
        self.crear()
        otra = self.crear(numero=202)
        self.client.force_login(self.gerente)
        respuesta = self.client.post(
            reverse('habitaciones:editar', args=[otra.pk]), self.datos
        )
        self.assertContains(respuesta, 'Ya existe una habitación con este número.')
        otra.refresh_from_db()
        self.assertEqual(otra.numero, 202)

    def test_no_se_edita_ningun_dato_de_habitacion_ocupada(self):
        habitacion = self.crear(estado='OCUPADA')
        url = reverse('habitaciones:editar', args=[habitacion.pk])
        self.client.force_login(self.gerente)

        respuesta = self.client.get(url, follow=True)
        self.assertRedirects(respuesta, self.url_lista)
        self.assertContains(respuesta, 'está ocupada: no se puede editar')

        for cambio in ({'numero': 150}, {'orientacion': 'PARQUE'}, {'capacidad': 4}):
            with self.subTest(cambio=cambio):
                respuesta = self.client.post(url, {**self.datos, **cambio})
                self.assertRedirects(respuesta, self.url_lista)
        habitacion.refresh_from_db()
        self.assertEqual(
            (habitacion.numero, habitacion.capacidad, habitacion.orientacion), (101, 2, 'MAR')
        )

    def test_servicio_rechaza_modificar_habitacion_ocupada(self):
        habitacion = self.crear(estado='OCUPADA')
        with self.assertRaises(services.HabitacionOcupadaError):
            services.modificar_habitacion(habitacion.pk, 150, 2, 'MAR')

    def test_lista_no_ofrece_editar_habitacion_ocupada(self):
        ocupada = self.crear(estado='OCUPADA')
        self.client.force_login(self.gerente)
        respuesta = self.client.get(self.url_lista)
        self.assertNotContains(respuesta, reverse('habitaciones:editar', args=[ocupada.pk]))
        self.assertContains(respuesta, 'No se puede editar una habitación ocupada')

    def test_modificar_no_acepta_campos_ajenos_al_formulario(self):
        habitacion = self.crear()
        self.client.force_login(self.gerente)
        self.client.post(
            reverse('habitaciones:editar', args=[habitacion.pk]),
            {**self.datos, 'estado': 'OCUPADA', 'eliminada': 'on'},
        )
        habitacion.refresh_from_db()
        self.assertTrue(habitacion.esta_vacante())
        self.assertFalse(habitacion.eliminada)

    def test_no_se_edita_habitacion_eliminada_o_inexistente(self):
        eliminada = self.crear(eliminada=True)
        self.client.force_login(self.gerente)
        for pk in (eliminada.pk, 9999):
            with self.subTest(pk=pk):
                url = reverse('habitaciones:editar', args=[pk])
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url, self.datos).status_code, 404)

    # Eliminación lógica (RF03 / HU06 / RN12)

    def test_gerente_elimina_logicamente(self):
        habitacion = self.crear()
        self.client.force_login(self.gerente)
        respuesta = self.client.post(
            reverse('habitaciones:eliminar', args=[habitacion.pk]), follow=True
        )
        self.assertRedirects(respuesta, self.url_lista)
        self.assertContains(respuesta, 'La habitación 101 se eliminó correctamente.')
        habitacion.refresh_from_db()
        self.assertTrue(habitacion.eliminada)
        self.assertEqual(list(respuesta.context['habitaciones']), [])

    def test_eliminar_registra_fecha_y_usuario(self):
        habitacion = self.crear()
        self.client.force_login(self.gerente)
        self.client.post(reverse('habitaciones:eliminar', args=[habitacion.pk]))
        habitacion.refresh_from_db()
        self.assertEqual(habitacion.eliminada_por, self.gerente)
        self.assertIsNotNone(habitacion.fecha_eliminacion)

    def test_modificar_registra_quien_edito(self):
        habitacion = self.crear()
        self.client.force_login(self.gerente)
        self.client.post(
            reverse('habitaciones:editar', args=[habitacion.pk]),
            {**self.datos, 'capacidad': 3},
        )
        habitacion.refresh_from_db()
        self.assertEqual(habitacion.editada_por, self.gerente)
        self.assertIsNotNone(habitacion.fecha_modificacion)

    def test_eliminar_solo_acepta_post(self):
        habitacion = self.crear()
        self.client.force_login(self.gerente)
        url = reverse('habitaciones:eliminar', args=[habitacion.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        habitacion.refresh_from_db()
        self.assertFalse(habitacion.eliminada)

    def test_no_se_elimina_habitacion_ocupada(self):
        habitacion = self.crear(estado='OCUPADA')
        self.client.force_login(self.gerente)
        respuesta = self.client.post(
            reverse('habitaciones:eliminar', args=[habitacion.pk]), follow=True
        )
        self.assertContains(respuesta, 'No se puede eliminar una habitación ocupada.')
        habitacion.refresh_from_db()
        self.assertFalse(habitacion.eliminada)

    def test_eliminar_dos_veces_responde_404(self):
        habitacion = self.crear(eliminada=True)
        self.client.force_login(self.gerente)
        respuesta = self.client.post(reverse('habitaciones:eliminar', args=[habitacion.pk]))
        self.assertEqual(respuesta.status_code, 404)

    # Restauración de habitaciones eliminadas (RN12 / RN15)

    def test_gerente_restaura_habitacion_eliminada_si_el_numero_esta_libre(self):
        habitacion = self.crear(eliminada=True)
        self.client.force_login(self.gerente)
        respuesta = self.client.post(
            reverse('habitaciones:restaurar', args=[habitacion.pk]), follow=True
        )
        self.assertRedirects(respuesta, reverse('habitaciones:eliminadas'))
        self.assertContains(respuesta, 'La habitación 101 se restauró correctamente.')
        habitacion.refresh_from_db()
        self.assertFalse(habitacion.eliminada)
        self.assertFalse(Habitacion.objects.filter(eliminada=True).exists())

    def test_no_se_restaura_si_existe_una_activa_con_el_mismo_numero(self):
        eliminada = self.crear(eliminada=True)
        self.crear()  # habitación activa con el mismo número
        self.client.force_login(self.gerente)
        respuesta = self.client.post(
            reverse('habitaciones:restaurar', args=[eliminada.pk]), follow=True
        )
        self.assertRedirects(respuesta, reverse('habitaciones:eliminadas'))
        self.assertContains(
            respuesta, 'ya existe una habitación activa con ese número'
        )
        eliminada.refresh_from_db()
        self.assertTrue(eliminada.eliminada)

    def test_restaurar_solo_acepta_post(self):
        habitacion = self.crear(eliminada=True)
        self.client.force_login(self.gerente)
        respuesta = self.client.get(
            reverse('habitaciones:restaurar', args=[habitacion.pk])
        )
        self.assertEqual(respuesta.status_code, 405)

    def test_no_se_restaura_habitacion_activa_ni_inexistente(self):
        activa = self.crear()
        self.client.force_login(self.gerente)
        for pk in (activa.pk, 9999):
            with self.subTest(pk=pk):
                respuesta = self.client.post(
                    reverse('habitaciones:restaurar', args=[pk])
                )
                self.assertEqual(respuesta.status_code, 404)

    def test_recepcionista_no_restaura(self):
        habitacion = self.crear(eliminada=True)
        self.client.force_login(self.recepcionista)
        respuesta = self.client.post(
            reverse('habitaciones:restaurar', args=[habitacion.pk])
        )
        self.assertEqual(respuesta.status_code, 403)
        habitacion.refresh_from_db()
        self.assertTrue(habitacion.eliminada)

    def test_lista_eliminadas_marca_numero_en_uso(self):
        self.crear(eliminada=True)
        self.crear()
        self.client.force_login(self.gerente)
        habitacion = list(
            self.client.get(reverse('habitaciones:eliminadas')).context['habitaciones']
        )[0]
        self.assertTrue(habitacion.numero_en_uso)

    def test_lista_eliminadas_muestra_restaurar_solo_al_gerente(self):
        habitacion = self.crear(eliminada=True)
        url = reverse('habitaciones:restaurar', args=[habitacion.pk])
        self.client.force_login(self.gerente)
        self.assertContains(self.client.get(reverse('habitaciones:eliminadas')), url)
        self.client.force_login(self.recepcionista)
        self.assertNotContains(self.client.get(reverse('habitaciones:eliminadas')), url)

    def test_eliminadas_muestra_el_id_interno(self):
        habitacion = self.crear(eliminada=True)
        self.client.force_login(self.recepcionista)
        self.assertContains(
            self.client.get(reverse('habitaciones:eliminadas')), f'#{habitacion.pk}'
        )

    def test_eliminadas_muestra_fecha_y_trazabilidad(self):
        habitacion = self.crear()
        self.client.force_login(self.gerente)
        self.client.post(reverse('habitaciones:eliminar', args=[habitacion.pk]))
        respuesta = self.client.get(reverse('habitaciones:eliminadas'))
        habitacion.refresh_from_db()
        self.assertContains(
            respuesta, habitacion.fecha_eliminacion.strftime('%d/%m/%Y')
        )
        self.assertContains(respuesta, 'Gerente')
        self.assertNotContains(respuesta, 'Sin registro')

    def test_restaurar_limpia_la_trazabilidad_de_eliminacion(self):
        habitacion = self.crear()
        self.client.force_login(self.gerente)
        self.client.post(reverse('habitaciones:eliminar', args=[habitacion.pk]))
        self.client.post(reverse('habitaciones:restaurar', args=[habitacion.pk]))
        habitacion.refresh_from_db()
        self.assertFalse(habitacion.eliminada)
        self.assertIsNone(habitacion.eliminada_por)
        self.assertIsNone(habitacion.fecha_eliminacion)

    def test_lista_muestra_acciones_solo_al_gerente(self):
        habitacion = self.crear()
        url_editar = reverse('habitaciones:editar', args=[habitacion.pk])
        url_eliminar = reverse('habitaciones:eliminar', args=[habitacion.pk])
        self.client.force_login(self.gerente)
        respuesta = self.client.get(self.url_lista)
        self.assertContains(respuesta, url_editar)
        self.assertContains(respuesta, url_eliminar)
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(self.url_lista)
        self.assertNotContains(respuesta, url_editar)
        self.assertNotContains(respuesta, url_eliminar)

    def test_recepcionista_no_modifica_ni_elimina(self):
        habitacion = self.crear()
        url_editar = reverse('habitaciones:editar', args=[habitacion.pk])
        url_eliminar = reverse('habitaciones:eliminar', args=[habitacion.pk])
        self.client.force_login(self.recepcionista)
        self.assertEqual(self.client.get(url_editar).status_code, 403)
        self.assertEqual(
            self.client.post(url_editar, {**self.datos, 'numero': 999}).status_code, 403
        )
        self.assertEqual(self.client.post(url_eliminar).status_code, 403)
        habitacion.refresh_from_db()
        self.assertEqual(habitacion.numero, 101)
        self.assertFalse(habitacion.eliminada)

    def test_acciones_sin_sesion_redirigen_al_login(self):
        habitacion = self.crear()
        url_editar = reverse('habitaciones:editar', args=[habitacion.pk])
        url_eliminar = reverse('habitaciones:eliminar', args=[habitacion.pk])
        self.assertRedirects(
            self.client.get(url_editar), f'{reverse("login")}?next={url_editar}'
        )
        self.assertRedirects(
            self.client.post(url_eliminar), f'{reverse("login")}?next={url_eliminar}',
            fetch_redirect_response=False,
        )
        habitacion.refresh_from_db()
        self.assertFalse(habitacion.eliminada)

    def test_crear_superusuario_asigna_rol_gerente(self):
        usuario = Usuario.objects.create_superuser('admin', nombre='Admin')
        self.assertTrue(usuario.es_gerente)


class HistorialHabitacionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from datetime import timedelta

        from django.utils import timezone

        from hospedaje.models import DetalleHospedaje, Hospedaje
        from pagos.models import Pago
        from pasajeros.models import Pasajero, Responsable

        cls.gerente = Usuario.objects.create_user('gerente', nombre='Gerente', rol=Usuario.Rol.GERENTE)
        cls.recepcionista = Usuario.objects.create_user(
            'recepcion', nombre='Recepción', rol=Usuario.Rol.RECEPCIONISTA
        )
        cls.habitacion = Habitacion.objects.create(
            numero=201, capacidad=2, orientacion='MAR', registrada_por=cls.gerente,
            estado=Habitacion.Disponibilidad.OCUPADA,
        )
        cls.otra = Habitacion.objects.create(
            numero=202, capacidad=2, orientacion='PARQUE', registrada_por=cls.gerente
        )
        ana = Pasajero.objects.create(rut='11111111-1', nombre='Ana Pérez')
        luis = Pasajero.objects.create(rut='22222222-2', nombre='Luis Soto')
        responsable = Responsable.objects.create(pasajero=ana)
        ahora = timezone.now()

        def hospedaje(dias, hace, estado, pasajeros, habitacion=None):
            h = Hospedaje.objects.create(
                fecha_ingreso=ahora - timedelta(days=hace),
                fecha_salida=ahora - timedelta(days=hace - dias),
                dias_estadia=dias, costo_total=20000 * dias * len(pasajeros), estado=estado,
                responsable=responsable, registrada_por=cls.recepcionista,
                pago=Pago.objects.create(monto=20000 * dias * len(pasajeros)),
            )
            detalle = DetalleHospedaje.objects.create(hospedaje=h, habitacion=habitacion or cls.habitacion)
            detalle.pasajeros.set(pasajeros)
            return h

        cls.finalizado = hospedaje(3, 10, Hospedaje.Estado.FINALIZADA, [ana, luis])
        cls.activo = hospedaje(2, 1, Hospedaje.Estado.ACTIVA, [ana])
        cls.ajeno = hospedaje(4, 20, Hospedaje.Estado.FINALIZADA, [luis], habitacion=cls.otra)
        cls.url = reverse('habitaciones:historial', args=[cls.habitacion.pk])

    def test_muestra_los_hospedajes_de_la_habitacion_y_su_resumen(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        historial = respuesta.context['historial']
        self.assertEqual([d.hospedaje for d in historial], [self.activo, self.finalizado])
        self.assertEqual(respuesta.context['total_hospedajes'], 2)
        self.assertEqual(respuesta.context['dias_ocupada'], 5)
        self.assertEqual(respuesta.context['pasajeros_distintos'], 2)
        self.assertEqual(respuesta.context['estadia_actual'].hospedaje, self.activo)
        self.assertContains(respuesta, 'Luis Soto')
        self.assertNotContains(respuesta, reverse('hospedaje:detalle', args=[self.ajeno.pk]) + '"')

    def test_gerente_tambien_puede_consultar(self):
        self.client.force_login(self.gerente)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_habitacion_sin_hospedajes(self):
        nueva = Habitacion.objects.create(numero=203, capacidad=1, orientacion='CERRO', registrada_por=self.gerente)
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(reverse('habitaciones:historial', args=[nueva.pk]))
        self.assertContains(respuesta, 'todavía no ha tenido hospedajes')

    def test_habitacion_eliminada_conserva_su_historial(self):
        Habitacion.objects.filter(pk=self.otra.pk).update(eliminada=True)
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(reverse('habitaciones:historial', args=[self.otra.pk]))
        self.assertContains(respuesta, 'fue eliminada')
        self.assertEqual(respuesta.context['total_hospedajes'], 1)

    def test_lista_enlaza_al_historial(self):
        self.client.force_login(self.recepcionista)
        self.assertContains(self.client.get(reverse('habitaciones:lista')), self.url)

    def test_muestra_el_id_interno(self):
        self.client.force_login(self.recepcionista)
        self.assertContains(self.client.get(self.url), f'#{self.habitacion.pk}')

    def test_muestra_el_checkout_con_usuario(self):
        from hospedaje.services import finalizar_hospedaje

        finalizar_hospedaje(self.activo.pk, usuario=self.recepcionista)
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'por Recepción')

    def test_inexistente_responde_404(self):
        self.client.force_login(self.recepcionista)
        self.assertEqual(self.client.get(reverse('habitaciones:historial', args=[9999])).status_code, 404)

    def test_sin_sesion_redirige_al_login(self):
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn(reverse('login'), respuesta.url)


class HabitacionesEliminadasTests(TestCase):
    # Mismo escenario que el historial: la habitación 202 tiene un hospedaje finalizado.
    setUpTestData = HistorialHabitacionTests.__dict__['setUpTestData']

    def test_muestra_solo_las_eliminadas_con_su_resumen(self):
        Habitacion.objects.filter(pk=self.otra.pk).update(eliminada=True)
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(reverse('habitaciones:eliminadas'))
        self.assertEqual(respuesta.status_code, 200)
        habitaciones = list(respuesta.context['habitaciones'])
        self.assertEqual(habitaciones, [self.otra])
        self.assertEqual(habitaciones[0].total_hospedajes, 1)
        self.assertContains(respuesta, reverse('habitaciones:historial', args=[self.otra.pk]))

    def test_sin_eliminadas(self):
        self.client.force_login(self.gerente)
        self.assertContains(self.client.get(reverse('habitaciones:eliminadas')), 'No hay habitaciones eliminadas')

    def test_lista_enlaza_a_eliminadas(self):
        self.client.force_login(self.recepcionista)
        self.assertContains(self.client.get(reverse('habitaciones:lista')), reverse('habitaciones:eliminadas'))

    def test_eliminadas_sin_sesion_redirige_al_login(self):
        self.assertEqual(self.client.get(reverse('habitaciones:eliminadas')).status_code, 302)
