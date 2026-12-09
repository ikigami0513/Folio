"""Display of amounts, shared by the admin and the dashboard template."""
from decimal import Decimal

from django.utils.formats import number_format


def euros(amount: Decimal) -> str:
    """Format an amount the French way, two decimals and a non-breaking space: ``664,81 €``.

    The non-breaking space (U+00A0) keeps the amount and its sign on one line.
    """
    return f"{number_format(amount, decimal_pos=2)} €"
