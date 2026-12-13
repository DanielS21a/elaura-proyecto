from django import forms
from django.contrib.auth.password_validation import validate_password

from .models import Usuario


class RegistrarPersonalForm(forms.Form):
    nombre = forms.CharField(
        label='Nombre completo',
        max_length=120,
    )
    email = forms.EmailField(
        label='Correo electrónico',
        required=False,
        max_length=254,
    )
    username = forms.CharField(
        label='Nombre de usuario',
        max_length=150,
    )
    password = forms.CharField(
        label='Contraseña',
        widget=forms.PasswordInput,
    )
    rol = forms.ChoiceField(
        label='Rol',
        choices=Usuario.Rol.choices,
        widget=forms.RadioSelect,
        initial=Usuario.Rol.RECEPCIONISTA,
    )

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if Usuario.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('Ya existe un usuario con ese nombre de usuario.')
        return username

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        if password:
            # Usuario temporal (sin guardar) para que los validadores
            # comparen la contraseña con el username y el nombre.
            usuario_temporal = Usuario(
                username=cleaned_data.get('username', ''),
                nombre=cleaned_data.get('nombre', ''),
            )
            try:
                validate_password(password, user=usuario_temporal)
            except forms.ValidationError as error:
                self.add_error('password', error)
        return cleaned_data

    def save(self):
        cleaned = self.cleaned_data
        return Usuario.objects.create_user(
            username=cleaned['username'],
            password=cleaned['password'],
            nombre=cleaned['nombre'],
            email=cleaned.get('email', ''),
            rol=cleaned['rol'],
        )


class MiCuentaForm(forms.ModelForm):
    """Edición de los datos propios: no permite cambiar el rol."""

    password = forms.CharField(
        label='Nueva contraseña (opcional)',
        required=False,
        widget=forms.PasswordInput,
    )

    class Meta:
        model = Usuario
        fields = ['nombre', 'email', 'username']
        labels = {
            'nombre': 'Nombre completo',
            'username': 'Nombre de usuario',
        }

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        duplicado = (
            Usuario.objects.filter(username__iexact=username)
            .exclude(pk=self.instance.pk)
            .exists()
        )
        if duplicado:
            raise forms.ValidationError('Ya existe un usuario con ese nombre de usuario.')
        return username

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        if password:
            usuario_temporal = Usuario(
                username=cleaned_data.get('username', self.instance.username),
                nombre=cleaned_data.get('nombre', self.instance.nombre),
            )
            try:
                validate_password(password, user=usuario_temporal)
            except forms.ValidationError as error:
                self.add_error('password', error)
        return cleaned_data

    def save(self, commit=True):
        usuario = super().save(commit=False)
        password = self.cleaned_data.get('password')
        if password:
            usuario.set_password(password)
        if commit:
            usuario.save()
        return usuario


class EditarPersonalForm(forms.ModelForm):
    # Se declara explícito para que RadioSelect no incluya la opción vacía "---------".
    rol = forms.ChoiceField(
        label='Rol',
        choices=Usuario.Rol.choices,
        widget=forms.RadioSelect,
    )
    email = forms.EmailField(
        label='Correo electrónico',
        required=False,
        max_length=254,
    )
    password = forms.CharField(
        label='Nueva contraseña (opcional)',
        required=False,
        widget=forms.PasswordInput,
    )

    class Meta:
        model = Usuario
        fields = ['nombre', 'email', 'username', 'rol']
        labels = {
            'nombre': 'Nombre completo',
            'username': 'Nombre de usuario',
        }

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        duplicado = (
            Usuario.objects.filter(username__iexact=username)
            .exclude(pk=self.instance.pk)
            .exists()
        )
        if duplicado:
            raise forms.ValidationError('Ya existe un usuario con ese nombre de usuario.')
        return username

    def clean(self):
        cleaned_data = super().clean()

        password = cleaned_data.get('password')
        if password:
            # Usuario temporal con los datos actualizados (sin guardar).
            usuario_temporal = Usuario(
                username=cleaned_data.get('username', self.instance.username),
                nombre=cleaned_data.get('nombre', self.instance.nombre),
            )
            try:
                validate_password(password, user=usuario_temporal)
            except forms.ValidationError as error:
                self.add_error('password', error)

        # Regla del último gerente: no se puede degradar al único gerente activo.
        # self.instance conserva aún el rol original (se actualiza después de clean()).
        nuevo_rol = cleaned_data.get('rol')
        if (
            self.instance.rol == Usuario.Rol.GERENTE
            and nuevo_rol == Usuario.Rol.RECEPCIONISTA
        ):
            gerentes_activos = Usuario.objects.filter(
                rol=Usuario.Rol.GERENTE, is_active=True
            ).count()
            if gerentes_activos <= 1:
                self.add_error(
                    'rol',
                    'No se puede degradar al último gerente activo del sistema.',
                )
        return cleaned_data

    def save(self, commit=True):
        usuario = super().save(commit=False)
        password = self.cleaned_data.get('password')
        if password:
            usuario.set_password(password)
        if commit:
            usuario.save()
        return usuario
