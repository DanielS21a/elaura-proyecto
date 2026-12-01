import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('habitaciones', '0001_initial'),
    ]

    operations = [
        migrations.AlterField(
            model_name='habitacion',
            name='capacidad',
            field=models.PositiveSmallIntegerField(
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(5),
                ],
                verbose_name='capacidad',
            ),
        ),
        migrations.AddConstraint(
            model_name='habitacion',
            constraint=models.CheckConstraint(
                condition=models.Q(('capacidad__lte', 5)),
                name='habitacion_capacidad_max',
            ),
        ),
    ]
