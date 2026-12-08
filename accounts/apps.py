from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """User accounts (authentication only, no household data)."""

    name = "accounts"
    verbose_name = "Utilisateurs"
