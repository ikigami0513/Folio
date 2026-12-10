"""Normalization of bin codes."""
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from inventory.services.locations import BIN_CODE_FORMAT_MESSAGE, normalize_bin_code


class NormalizeBinCodeTests(SimpleTestCase):
    def test_valid_codes_normalized(self) -> None:
        for raw, expected in [
            (" a-4-2 ", "A-4-2"),
            ("B-12", "B-12"),
            ("MUR1-E2-B4", "MUR1-E2-B4"),
            ("a-1-2-3", "A-1-2-3"),
            ("A-4\n", "A-4"),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_bin_code(raw), expected)

    def test_invalid_codes_refused(self) -> None:
        for raw in [
            "", "   ", "A", "A-", "-A", "A--2", "A 4-2", "A - 4", "A-4-2-1-5",
            "É-1", "A_1-2", "A-4\nB", "A-4\nB-2", "../x", "٣-1",
        ]:
            with self.subTest(raw=raw):
                with self.assertRaises(ValidationError) as caught:
                    normalize_bin_code(raw)
                self.assertEqual(caught.exception.messages, [BIN_CODE_FORMAT_MESSAGE])
