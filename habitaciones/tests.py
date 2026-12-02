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

    def test_modificar_no_cambia_capacidad_de_habitacion_ocupada(self):
        habitacion = self.crear(estado='OCUPADA')
        url = reverse('habitaciones:editar', args=[habitacion.pk])
        self.client.force_login(self.gerente)
        respuesta = self.client.post(url, {**self.datos, 'capacidad': 4})
        self.assertContains(
            respuesta, 'No se puede cambiar la capacidad de una habitación ocupada.'
        )
        respuesta = self.client.post(url, {**self.datos, 'orientacion': 'PARQUE'})
        self.assertRedirects(respuesta, self.url_lista)
        habitacion.refresh_from_db()
        self.assertEqual((habitacion.capacidad, habitacion.orientacion), (2, 'PARQUE'))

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
