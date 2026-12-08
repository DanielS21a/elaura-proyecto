from django import forms

from .models import Pago


class PagoForm(forms.Form):
    """Pantalla de pago simulada (RF10): el monto no se envía, lo calcula el servidor."""

    medio = forms.ChoiceField(
        label='Medio de pago',
        choices=Pago.Medio.choices,
        initial=Pago.Medio.EFECTIVO,
        widget=forms.RadioSelect,
    )
    acepta_precio = forms.BooleanField(
        label='El cliente conoce y acepta el precio total del hospedaje.',
        error_messages={'required': 'El cliente debe aceptar el precio para concretar el hospedaje.'},
    )
    consentimiento_firmado = forms.BooleanField(
        label='Todos los pasajeros firmaron el consentimiento de datos personales.',
        error_messages={'required': 'Todos los pasajeros deben firmar el consentimiento de datos.'},
    )


class FiltroPagosForm(forms.Form):
    q = forms.CharField(
        label='Buscar',
        required=False,
        max_length=60,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'type': 'search',
            'placeholder': 'RUT, responsable o N° de hospedaje',
            'autocomplete': 'off',
        }),
    )
    medio = forms.ChoiceField(
        label='Medio de pago',
        required=False,
        choices=[('', 'Todos los medios')] + list(Pago.Medio.choices),
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    desde = forms.DateField(
        label='Desde',
        required=False,
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
    )
    hasta = forms.DateField(
        label='Hasta',
        required=False,
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
    )

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get('desde'), datos.get('hasta')
        if desde and hasta and desde > hasta:
            self.add_error('hasta', 'La fecha final debe ser posterior a la inicial.')
        return datos
