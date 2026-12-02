from django.core.validators import MinValueValidator
from django.db import models


class Pago(models.Model):
    monto = models.PositiveIntegerField(validators=[MinValueValidator(1)])   # CLP, entero
    fecha_hora = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'Pago N° {self.pk}: ${self.monto:,} CLP'.replace(',', '.')
