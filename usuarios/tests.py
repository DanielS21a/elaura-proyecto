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


class MiCuentaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = Usuario.objects.create_user(
            username='gerente_cuenta',
            password='clave-segura-123',
            nombre='Gerente de Prueba',
            rol=Usuario.Rol.GERENTE,
            email='gerente@elaura.cl',
        )

    def test_sin_sesion_redirige_al_login(self):
        respuesta = self.client.get(reverse('mi_cuenta'))
        self.assertRedirects(
            respuesta,
            f"{reverse('login')}?next={reverse('mi_cuenta')}",
        )

    def test_muestra_los_datos_del_usuario(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse('mi_cuenta'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Gerente de Prueba')
        self.assertContains(respuesta, 'gerente@elaura.cl')
        self.assertContains(respuesta, 'Cerrar sesión')

    def test_el_navbar_enlaza_a_mi_cuenta(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse('inicio'))
        self.assertContains(respuesta, reverse('mi_cuenta'))


class GestionCuentasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user(
            username='gerente_gestion',
            password='clave-segura-123',
            nombre='Gerente Gestión',
            rol=Usuario.Rol.GERENTE,
        )
        cls.recepcionista = Usuario.objects.create_user(
            username='recepcion_gestion',
            password='clave-segura-123',
            nombre='Recepcionista Gestión',
            rol=Usuario.Rol.RECEPCIONISTA,
        )
        cls.inactivo = Usuario.objects.create_user(
            username='cuenta_inactiva',
            password='clave-segura-123',
            nombre='Cuenta Inactiva',
            rol=Usuario.Rol.RECEPCIONISTA,
        )
        cls.inactivo.is_active = False
        cls.inactivo.save(update_fields=['is_active'])

    def test_lista_se_accede_desde_la_raiz_de_usuarios(self):
        self.client.force_login(self.gerente)
        self.assertEqual(reverse('lista_usuarios'), '/usuarios/')
        respuesta = self.client.get(reverse('lista_usuarios'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, 'usuarios/lista.html')

    def test_ruta_antigua_usuarios_usuarios_ya_no_existe(self):
        self.client.force_login(self.gerente)
        self.assertEqual(self.client.get('/usuarios/usuarios/').status_code, 404)

    def test_lista_muestra_estado_y_accion_restaurar(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.get(reverse('lista_usuarios'))
        self.assertContains(respuesta, 'Activo')
        self.assertContains(respuesta, 'Inactivo')
        self.assertContains(respuesta, 'Restaurar')
        self.assertContains(respuesta, reverse('perfil_personal', args=[self.inactivo.pk]))

    def test_gerente_ve_perfil_de_cuenta_inactiva(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.get(reverse('perfil_personal', args=[self.inactivo.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Cuenta Inactiva')
        self.assertContains(respuesta, 'Inactiva')
        self.assertContains(respuesta, 'Restaurar cuenta')

    def test_recepcionista_no_puede_ver_el_perfil(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(reverse('perfil_personal', args=[self.inactivo.pk]))
        self.assertEqual(respuesta.status_code, 403)

    def test_gerente_restaura_una_cuenta(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.post(
            reverse('restaurar_personal', args=[self.inactivo.pk]),
            follow=True,
        )
        self.assertContains(respuesta, 'restaurada correctamente')
        self.inactivo.refresh_from_db()
        self.assertTrue(self.inactivo.is_active)

    def test_restaurar_solo_acepta_post(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.get(reverse('restaurar_personal', args=[self.inactivo.pk]))
        self.assertEqual(respuesta.status_code, 405)

    def test_recepcionista_no_puede_restaurar_una_cuenta(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.post(reverse('restaurar_personal', args=[self.inactivo.pk]))
        self.assertEqual(respuesta.status_code, 403)
        self.inactivo.refresh_from_db()
        self.assertFalse(self.inactivo.is_active)


class CorreoPersonalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gerente = Usuario.objects.create_user(
            username='gerente_correo',
            password='clave-segura-123',
            nombre='Gerente Correo',
            rol=Usuario.Rol.GERENTE,
        )
        cls.usuario = Usuario.objects.create_user(
            username='usuario_correo',
            password='clave-segura-123',
            nombre='Usuario Correo',
            rol=Usuario.Rol.RECEPCIONISTA,
        )

    def test_registrar_usuario_guarda_el_correo(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.post(reverse('registrar_personal'), {
            'nombre': 'Nuevo Usuario',
            'email': 'nuevo@elaura.cl',
            'username': 'nuevo_correo',
            'password': 'clave-segura-123',
            'rol': Usuario.Rol.RECEPCIONISTA,
        })
        self.assertRedirects(respuesta, reverse('lista_usuarios'))
        nuevo = Usuario.objects.get(username='nuevo_correo')
        self.assertEqual(nuevo.email, 'nuevo@elaura.cl')

    def test_editar_usuario_permite_cambiar_el_correo(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.post(
            reverse('editar_personal', args=[self.usuario.pk]),
            {
                'nombre': self.usuario.nombre,
                'email': 'actualizado@elaura.cl',
                'username': self.usuario.username,
                'rol': self.usuario.rol,
                'password': '',
            },
        )
        self.assertRedirects(respuesta, reverse('lista_usuarios'))
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.email, 'actualizado@elaura.cl')

    def test_correo_invalido_muestra_error(self):
        self.client.force_login(self.gerente)
        respuesta = self.client.post(reverse('registrar_personal'), {
            'nombre': 'Nuevo Usuario',
            'email': 'no-es-un-correo',
            'username': 'nuevo_correo',
            'password': 'clave-segura-123',
            'rol': Usuario.Rol.RECEPCIONISTA,
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('email', respuesta.context['form'].errors)
        self.assertFalse(Usuario.objects.filter(username='nuevo_correo').exists())


class EditarMiCuentaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = Usuario.objects.create_user(
            username='mi_cuenta',
            password='clave-segura-123',
            nombre='Mi Cuenta',
            email='mi@elaura.cl',
            rol=Usuario.Rol.GERENTE,
        )
        cls.recepcionista = Usuario.objects.create_user(
            username='recepcion_mi_cuenta',
            password='clave-segura-123',
            nombre='Recepcionista Mi Cuenta',
            rol=Usuario.Rol.RECEPCIONISTA,
        )

    def test_mi_cuenta_enlaza_a_la_edicion(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse('mi_cuenta'))
        self.assertContains(respuesta, reverse('editar_mi_cuenta'))

    def test_recepcionista_no_ve_el_boton_de_edicion(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(reverse('mi_cuenta'))
        self.assertNotContains(respuesta, reverse('editar_mi_cuenta'))

    def test_recepcionista_no_puede_editar_su_cuenta(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.get(reverse('editar_mi_cuenta'))
        self.assertEqual(respuesta.status_code, 403)

    def test_recepcionista_no_puede_enviar_cambios_a_su_cuenta(self):
        self.client.force_login(self.recepcionista)
        respuesta = self.client.post(reverse('editar_mi_cuenta'), {
            'nombre': 'Nombre cambiado',
            'email': 'cambiado@elaura.cl',
            'username': 'recepcion_mi_cuenta',
            'password': '',
        })
        self.assertEqual(respuesta.status_code, 403)
        self.recepcionista.refresh_from_db()
        self.assertEqual(self.recepcionista.nombre, 'Recepcionista Mi Cuenta')

    def test_formulario_precargado_con_los_datos(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse('editar_mi_cuenta'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Mi Cuenta')
        self.assertContains(respuesta, 'mi@elaura.cl')

    def test_actualiza_nombre_correo_y_usuario(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.post(reverse('editar_mi_cuenta'), {
            'nombre': 'Nombre Actualizado',
            'email': 'nuevo@elaura.cl',
            'username': 'mi_cuenta_nueva',
            'password': '',
        })
        self.assertRedirects(respuesta, reverse('mi_cuenta'))
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.nombre, 'Nombre Actualizado')
        self.assertEqual(self.usuario.email, 'nuevo@elaura.cl')
        self.assertEqual(self.usuario.username, 'mi_cuenta_nueva')

    def test_cambiar_contrasena_mantiene_la_sesion(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.post(reverse('editar_mi_cuenta'), {
            'nombre': self.usuario.nombre,
            'email': self.usuario.email,
            'username': self.usuario.username,
            'password': 'nueva-clave-segura-456',
        }, follow=True)
        self.assertContains(respuesta, 'Tu cuenta fue actualizada correctamente.')
        self.assertContains(respuesta, 'Datos de la cuenta')
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('nueva-clave-segura-456'))

    def test_no_permite_usar_un_usuario_existente(self):
        Usuario.objects.create_user(
            username='ocupado',
            password='clave-segura-123',
            nombre='Ocupado',
            rol=Usuario.Rol.RECEPCIONISTA,
        )
        self.client.force_login(self.usuario)
        respuesta = self.client.post(reverse('editar_mi_cuenta'), {
            'nombre': self.usuario.nombre,
            'email': self.usuario.email,
            'username': 'ocupado',
            'password': '',
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('username', respuesta.context['form'].errors)

    def test_no_permite_cambiar_el_rol(self):
        self.client.force_login(self.usuario)
        self.client.post(reverse('editar_mi_cuenta'), {
            'nombre': self.usuario.nombre,
            'email': self.usuario.email,
            'username': self.usuario.username,
            'password': '',
            'rol': Usuario.Rol.RECEPCIONISTA,
        })
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.rol, Usuario.Rol.GERENTE)
