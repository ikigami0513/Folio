"""Database-level guarantees the ledger relies on."""
from django.db import connection
from django.test import TestCase


class SqliteSettingsTests(TestCase):
    def test_foreign_keys_enforced(self) -> None:
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA foreign_keys")
            self.assertEqual(cursor.fetchone()[0], 1)
