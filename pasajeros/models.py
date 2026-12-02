from django.db import models


class Pasajero(models.Model):
    rut = models.CharField(max_length=12, primary_key=True)   # normalizado: 12345678-9
    nombre = models.CharField(max_length=120)
    telefono = models.CharField(max_length=20, blank=True)
    correo = models.EmailField(blank=True)
    documento = models.OneToOneField(                          # nulo hasta que se genera el consentimiento
        "consentimiento.DocumentoConsentimiento", null=True, blank=True,
        on_delete=models.PROTECT, related_name="pasajero",
    )

    def __str__(self):
        return f'{self.nombre} (RUT {self.rut})'


class Responsable(models.Model):                               # especialización de Pasajero
    pasajero = models.OneToOneField(
        Pasajero, primary_key=True, on_delete=models.PROTECT, related_name="como_responsable"
    )

    def __str__(self):
        return f'Responsable: {self.pasajero.nombre} (RUT {self.pasajero_id})'
