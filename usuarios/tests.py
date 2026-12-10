from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .models import Usuario


class LoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = Usuario.objects.create_user(
            username='recepcion',
            password='clave-segura-123',
            nombre='Ana Recepción',
            rol=Usuario.Rol.RECEPCIONISTA,
        )

    def iniciar_sesion(self, url=None):
        return self.client.post(
            url or reverse('login'),
            {'username': 'recepcion', 'password': 'clave-segura-123'},
        )

    def intento_fallido(self, username='recepcion'):
        return self.client.post(reverse('login'), {'username': username, 'password': 'incorrecta'})

    def test_cuatro_intentos_fallidos_no_bloquean(self):
        for _ in range(4):
            self.assertEqual(self.intento_fallido().status_code, 200)
        self.assertRedirects(self.iniciar_sesion(), reverse('inicio'))

    def test_login_fallido_muestra_intentos_restantes(self):
        respuesta = self.intento_fallido()
        self.assertContains(respuesta, 'Intento fallido 1 de 5.')
        self.assertContains(respuesta, 'Le quedan 4 intentos')
        for _ in range(3):
            respuesta = self.intento_fallido()
        self.assertContains(respuesta, 'Intento fallido 4 de 5.')
        self.assertContains(respuesta, 'Le queda 1 intento')

    def test_usuario_inexistente_tambien_cuenta_intentos(self):
        respuesta = self.intento_fallido(username='no-existe')
        self.assertContains(respuesta, 'Le quedan 4 intentos')

    def test_quinto_intento_fallido_bloquea_temporalmente(self):
        for _ in range(4):
            self.intento_fallido()
        respuesta = self.intento_fallido()
        self.assertEqual(respuesta.status_code, 429)
        self.assertContains(respuesta, 'Acceso bloqueado temporalmente', status_code=429)
        # Bloqueado, ni siquiera la contraseña correcta permite entrar.
        respuesta = self.iniciar_sesion()
        self.assertEqual(respuesta.status_code, 429)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_bloqueo_de_un_usuario_no_afecta_a_otro(self):
        for _ in range(5):
            self.intento_fallido(username='otro')
        self.assertRedirects(self.iniciar_sesion(), reverse('inicio'))

    def test_login_correcto_reinicia_el_contador(self):
        for _ in range(4):
            self.intento_fallido()
        self.iniciar_sesion()
        self.client.logout()
        for _ in range(4):
            self.assertEqual(self.intento_fallido().status_code, 200)

    def test_desbloqueo_manual(self):
        for _ in range(5):
            self.intento_fallido()
        call_command('axes_reset_username', 'recepcion', verbosity=0)
        self.assertRedirects(self.iniciar_sesion(), reverse('inicio'))

    def test_url_del_login(self):
        self.assertEqual(reverse('login'), '/usuarios/login/')
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)

    def test_login_redirige_al_inicio(self):
        self.assertRedirects(self.iniciar_sesion(), reverse('inicio'))

    def test_login_respeta_next(self):
        destino = reverse('habitaciones:lista') + '?orden=numero'
        respuesta = self.iniciar_sesion(f"{reverse('login')}?next={destino}")
        self.assertRedirects(respuesta, destino, fetch_redirect_response=False)

    def test_usuario_con_sesion_no_ve_el_login(self):
        self.client.force_login(self.usuario)
        self.assertRedirects(
            self.client.get(reverse('login')), reverse('inicio')
        )

    def test_logout_vuelve_al_login(self):
        self.client.force_login(self.usuario)
        self.assertRedirects(self.client.post(reverse('logout')), reverse('login'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_inicio_muestra_home_con_sesion(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse('inicio'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, 'home.html')
        self.assertContains(respuesta, 'Ana Recepción')


class DesbloquearPersonalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user(
            username='gerente', password='clave-segura-123', nombre='Gerente', rol=Usuario.Rol.GERENTE,
        )
        cls.recepcionista = Usuario.objects.create_user(
            username='recepcion', password='clave-segura-123', nombre='Ana', rol=Usuario.Rol.RECEPCIONISTA,
        )

    def bloquear(self, username='recepcion'):
        for _ in range(5):
            self.client.post(reverse('login'), {'username': username, 'password': 'incorrecta'})

    def url(self, usuario=None):
        return reverse('desbloquear_personal', args=[(usuario or self.recepcionista).pk])

    def test_lista_marca_al_usuario_bloqueado(self):
        self.bloquear()
        self.client.force_login(self.gerente)
        respuesta = self.client.get(reverse('lista_usuarios'))
        self.assertContains(respuesta, 'Bloqueado')
        self.assertContains(respuesta, self.url())

    def test_lista_sin_bloqueos_no_muestra_desbloquear(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.get(reverse('lista_usuarios'))
        self.assertNotContains(respuesta, 'Desbloquear')

    def test_gerente_desbloquea_y_el_usuario_puede_entrar(self):
        self.bloquear()
        self.client.force_login(self.gerente)
        respuesta = self.client.post(self.url(), follow=True)
        self.assertContains(respuesta, 'desbloqueado')
        self.assertNotContains(respuesta, 'bi-lock-fill')

        self.client.logout()
        respuesta = self.client.post(
            reverse('login'), {'username': 'recepcion', 'password': 'clave-segura-123'}
        )
        self.assertRedirects(respuesta, reverse('inicio'))

    def test_recepcionista_no_puede_desbloquear(self):
        self.bloquear(username='gerente')
        self.client.force_login(self.recepcionista)
        self.assertEqual(self.client.post(self.url(self.gerente)).status_code, 403)

    def test_solo_acepta_post(self):
        self.client.force_login(self.gerente)
        self.assertEqual(self.client.get(self.url()).status_code, 405)


class CifradoContrasenaTests(TestCase):
    def test_contrasena_nueva_se_guarda_con_argon2id(self):
        usuario = Usuario.objects.create_user(
            username='nuevo', password='clave-segura-123', nombre='Nuevo', rol=Usuario.Rol.RECEPCIONISTA,
        )
        self.assertTrue(usuario.password.startswith('argon2$argon2id$'))
        self.assertTrue(usuario.check_password('clave-segura-123'))

    def test_hash_antiguo_se_actualiza_a_argon2id_al_iniciar_sesion(self):
        from django.contrib.auth.hashers import make_password

        usuario = Usuario.objects.create_user(username='antiguo', nombre='Antiguo', rol=Usuario.Rol.RECEPCIONISTA)
        Usuario.objects.filter(pk=usuario.pk).update(password=make_password('clave-segura-123', hasher='pbkdf2_sha256'))

        respuesta = self.client.post(reverse('login'), {'username': 'antiguo', 'password': 'clave-segura-123'})
        self.assertRedirects(respuesta, reverse('inicio'))
        usuario.refresh_from_db()
        self.assertTrue(usuario.password.startswith('argon2$argon2id$'))
