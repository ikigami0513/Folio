"""Field validators shared across apps.

``validate_period`` lives here rather than in ``budget`` because ``documents``
needs it too and must never import ``budget`` (dependency graph, see
``docs/ARCHITECTURE_MASTER.md`` section 3).

Migrations serialize a ``RegexValidator`` by value (regex and message), not by
import path: moving it here changes no migration, as long as both stay
byte-for-byte identical.
"""
from django.core.validators import RegexValidator

PERIOD_FORMAT_MESSAGE = "La période doit être au format AAAA-MM (ex. 2026-12)."

# Anchored with \Z, not $: in Python regexes "$" also matches before a final newline.
validate_period = RegexValidator(
    regex=r"^\d{4}-(0[1-9]|1[0-2])\Z", message=PERIOD_FORMAT_MESSAGE
)
