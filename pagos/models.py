from django.core.validators import MinValueValidator
from django.db import models


class Pago(models.Model):
    class Medio(models.TextChoices):
        EFECTIVO = 'EFECTIVO', 'Efectivo'
        DEBITO = 'DEBITO', 'Tarjeta de débito'
        CREDITO = 'CREDITO', 'Tarjeta de crédito'
        TRANSFERENCIA = 'TRANSFERENCIA', 'Transferencia'

    monto = models.PositiveIntegerField(validators=[MinValueValidator(1)])   # CLP, entero
    medio = models.CharField(max_length=15, choices=Medio.choices, default=Medio.EFECTIVO)
    fecha_hora = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['fecha_hora'])]

    def __str__(self):
        return f'Pago N° {self.pk}: ${self.monto:,} CLP'.replace(',', '.')
