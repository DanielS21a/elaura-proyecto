"""Regla nueva: no existen hospedajes pendientes de pago.

Los hospedajes activos que se registraron antes sin pago quedan anulados y sus habitaciones vacantes.
"""

from django.db import migrations


def anular_sin_pago(apps, schema_editor):
    Hospedaje = apps.get_model('hospedaje', 'Hospedaje')
    Habitacion = apps.get_model('habitaciones', 'Habitacion')

    pendientes = Hospedaje.objects.filter(estado='ACTIVA', pago__isnull=True)
    Habitacion.objects.filter(detalles__hospedaje__in=pendientes).update(estado='VACANTE')
    pendientes.update(estado='ANULADA', eliminada=True)


class Migration(migrations.Migration):

    dependencies = [
        ('habitaciones', '0002_capacidad_maxima'),
        ('hospedaje', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(anular_sin_pago, migrations.RunPython.noop),
    ]
