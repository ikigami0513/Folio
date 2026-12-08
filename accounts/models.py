"""Custom user model, declared before the first migration.

Swapping the user model on an existing database is very costly, so an empty
subclass is created up front. Household data never goes here: it lives in
``budget.HouseholdMember``.
"""
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Folio login account; intentionally identical to Django's default user."""
