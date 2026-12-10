from django.core.cache import cache

from .services import ejecutar_checkout

# Cada cuántos segundos, como máximo, se revisan los hospedajes vencidos durante la navegación.
INTERVALO_REVISION = 60
CLAVE_CACHE = 'hospedaje:ultima_revision_checkout'


class CheckoutAutomaticoMiddleware:
    """Respaldo del comando programado: antes de atender a un usuario con sesión, finaliza
    los hospedajes cuya estadía ya se cumplió, para que las pantallas nunca muestren
    habitaciones ocupadas por estadías vencidas. Se ejecuta como máximo una vez por minuto."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and cache.add(CLAVE_CACHE, True, INTERVALO_REVISION):
            ejecutar_checkout()
        return self.get_response(request)
