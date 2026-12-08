"""Checks that the custom user model is the one Django uses."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import User


class UserModelTests(TestCase):
    def test_auth_user_model_is_custom(self) -> None:
        self.assertIs(get_user_model(), User)

    def test_create_superuser(self) -> None:
        user = User.objects.create_superuser("admin", "admin@example.test", "unused-pw-123")
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)

    def test_str_uses_first_name(self) -> None:
        user = User.objects.create_user(username="alice", first_name="Alice")
        self.assertEqual(str(user), "Alice")

    def test_str_falls_back_to_username(self) -> None:
        user = User.objects.create_user(username="bob")
        self.assertEqual(str(user), "bob")
