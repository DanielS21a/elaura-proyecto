from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q


class Hospedaje(models.Model):
    class Estado(models.TextChoices):
        ACTIVA = "ACTIVA", "Activa"
        FINALIZADA = "FINALIZADA", "Finalizada"
        ANULADA = "ANULADA", "Anulada"

    fecha_ingreso = models.DateTimeField()
    fecha_salida = models.DateTimeField()
    dias_estadia = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(settings.MAX_DIAS_ESTADIA)]
    )
    costo_total = models.PositiveIntegerField(default=0)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ACTIVA)
    eliminada = models.BooleanField(default=False)
    responsable = models.ForeignKey("pasajeros.Responsable", on_delete=models.PROTECT, related_name="hospedajes")
    registrada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="hospedajes")
    finalizada_por = models.ForeignKey(                      # nulo si el check-out fue automático
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="hospedajes_finalizados",
        verbose_name="finalizada por",
    )
    fecha_finalizacion = models.DateTimeField(null=True, blank=True)  # cuándo se hizo el check-out
    pago = models.OneToOneField(                               # nulo hasta que se paga (equivale a "con check-in")
        "pagos.Pago", null=True, blank=True, on_delete=models.PROTECT, related_name="hospedaje"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(dias_estadia__gte=1), name="hospedaje_dias_min"),
            models.CheckConstraint(
                condition=Q(dias_estadia__lte=settings.MAX_DIAS_ESTADIA),
                name="hospedaje_dias_max",
            ),
            models.CheckConstraint(condition=Q(fecha_salida__gt=F("fecha_ingreso")), name="hospedaje_fechas_validas"),
            models.CheckConstraint(condition=Q(eliminada=False) | Q(estado="ANULADA"), name="hospedaje_eliminada_es_anulada"),
        ]
        indexes = [models.Index(fields=["estado", "fecha_salida"])]

    def __str__(self):
        return (
            f'Hospedaje N° {self.pk} de {self.dias_estadia} día(s) '
            f'- {self.get_estado_display()}'
        )


class DetalleHospedaje(models.Model):
    hospedaje = models.ForeignKey(Hospedaje, on_delete=models.CASCADE, related_name="detalles")
    habitacion = models.ForeignKey("habitaciones.Habitacion", on_delete=models.PROTECT, related_name="detalles")
    pasajeros = models.ManyToManyField("pasajeros.Pasajero", related_name="detalles")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["hospedaje", "habitacion"], name="uq_hospedaje_habitacion")]

    def __str__(self):
        return f'Hospedaje N° {self.hospedaje_id} - Habitación N° {self.habitacion.numero}'
