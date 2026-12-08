from django import template

register = template.Library()


@register.filter
def clp(monto):
    """Formatea un monto entero en pesos chilenos: 120000 -> $120.000."""
    try:
        return f'${int(monto):,}'.replace(',', '.')
    except (TypeError, ValueError):
        return ''
