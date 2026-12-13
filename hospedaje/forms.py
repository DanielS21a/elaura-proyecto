from django import forms
from django.conf import settings

from .services import normalizar_y_validar_rut


class SolicitudHospedajeForm(forms.Form):
    cantidad_pasajeros = forms.IntegerField(
        label='Cantidad de pasajeros',
        min_value=1,
        widget=forms.NumberInput(
            attrs={
                'class': 'form-control form-control-lg',
                'placeholder': 'Ej.: 2',
                'autofocus': True,
                'inputmode': 'numeric',
                'min': 1,
            }
        ),
    )
    dias_estadia = forms.IntegerField(
        label='Días de estadía',
        min_value=1,
        max_value=settings.MAX_DIAS_ESTADIA,
        help_text='Máximo %d días.' % settings.MAX_DIAS_ESTADIA,
        widget=forms.NumberInput(
            attrs={
                'class': 'form-control form-control-lg',
                'placeholder': 'Ej.: 3',
                'inputmode': 'numeric',
                'min': 1,
                'max': settings.MAX_DIAS_ESTADIA,
            }
        ),
    )


class PasajeroForm(forms.Form):
    rut = forms.CharField(
        label='RUT',
        max_length=12,
        widget=forms.TextInput(
            attrs={'class': 'form-control form-control-lg', 'placeholder': 'Ej.: 12345678-9'}
        ),
    )
    nombre = forms.CharField(
        label='Nombre completo',
        max_length=120,
        widget=forms.TextInput(
            attrs={'class': 'form-control form-control-lg', 'placeholder': 'Ej.: Ana Pérez'}
        ),
    )

    def clean_rut(self):
        rut = self.cleaned_data['rut']
        return normalizar_y_validar_rut(rut)
