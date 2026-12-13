"""Display of amounts in ``projects``, shared by the admin and the dashboard template."""
from decimal import Decimal

from django.utils.formats import number_format


def format_euros(amount: Decimal) -> str:
    """French amount with two decimals and a non-breaking space: ``1 234,50 €``.

    Local to ``projects``: the same rule as ``budget/formatting.py``, which this
    app may not import (dependency graph, guarded by ``test_models.py``). Kept
    out of ``projects/admin.py`` so that the template filter never imports the
    admin module.
    """
    return f"{number_format(amount, decimal_pos=2)} €"
