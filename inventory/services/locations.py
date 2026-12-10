"""Storage locations: normalization of the bin codes written on the shelves.

Imports no model: ``inventory.models`` imports this module.
"""
import re

from django.core.exceptions import ValidationError

BIN_CODE_FORMAT_MESSAGE = (
    "Le code de bac doit comporter 2 à 4 segments de lettres sans accent ou de "
    "chiffres, séparés par des tirets et sans espace (exemple : A-4-2)."
)

_BIN_CODE_PATTERN = re.compile(r"[A-Z0-9]+(-[A-Z0-9]+){1,3}")


def normalize_bin_code(raw_code: str) -> str:
    """Return the bin code in its only stored form (``" a-4-2 "`` -> ``A-4-2``).

    One spelling per bin keeps searches and sorting reliable. An inner space is
    refused rather than removed: ``A 4-2`` would silently become ``A4-2``,
    which is another bin.
    """
    code = raw_code.strip().upper()
    # fullmatch, not "$", which would also accept a trailing newline.
    if not _BIN_CODE_PATTERN.fullmatch(code):
        raise ValidationError(BIN_CODE_FORMAT_MESSAGE)
    return code
