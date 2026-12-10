from django.core.management.base import BaseCommand

from hospedaje.services import ejecutar_checkout


class Command(BaseCommand):
    help = (
        'Realiza el check-out automático (RN10): finaliza los hospedajes cuya estadía '
        'ya se cumplió y deja sus habitaciones vacantes. Pensado para Heroku Scheduler.'
    )

    def handle(self, *args, **options):
        finalizados = ejecutar_checkout()
        if finalizados:
            lista = ', '.join(f'N° {pk}' for pk in finalizados)
            self.stdout.write(self.style.SUCCESS(f'Check-out automático de {len(finalizados)} hospedaje(s): {lista}.'))
        else:
            self.stdout.write('No hay hospedajes con la estadía cumplida.')
