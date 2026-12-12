"""Factories of fictitious data for the projects tests (never real data)."""
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser
from django.db import models

from projects.models import (
    LinkType,
    Project,
    ProjectCategory,
    ProjectMembership,
    ProjectRole,
    SupplyItem,
    Task,
)


def make_user(username: str = "alice", **fields: object) -> AbstractUser:
    """Return the fictitious user with this username, created on first use.

    ``fields`` (``is_active``, ``is_superuser``...) only apply at creation.
    """
    return get_user_model().objects.get_or_create(username=username, defaults=fields)[0]


def make_category(name: str = "Homelab") -> ProjectCategory:
    """Return the fictitious category with this name, created on first use."""
    return ProjectCategory.objects.get_or_create(name=name)[0]


def make_link_type(name: str = "Dépôt de code") -> LinkType:
    """Return the fictitious link type with this name, created on first use."""
    return LinkType.objects.get_or_create(name=name)[0]


def make_project(**overrides: object) -> Project:
    """Insert a fictitious project, without any member, in the shared category."""
    fields: dict[str, object] = {"name": "Serveur fictif", "slug": "serveur-fictif"}
    fields.update(overrides)
    if "category" not in fields:
        fields["category"] = make_category()
    return Project.objects.create(**fields)


def make_membership(
    project: Project, user: AbstractUser, role: str = ProjectRole.EDITOR
) -> ProjectMembership:
    """Insert a membership directly, bypassing the services (test setup only)."""
    return ProjectMembership.objects.create(project=project, user=user, role=role)


def make_task(project: Project, **overrides: object) -> Task:
    """Insert a fictitious task through ``save()``, without ``full_clean()``."""
    fields: dict[str, object] = {"title": "Tâche fictive"}
    fields.update(overrides)
    return Task.objects.create(project=project, **fields)


def make_supply(project: Project, **overrides: object) -> SupplyItem:
    """Insert a fictitious supply directly, bypassing ``create_supply()``."""
    fields: dict[str, object] = {"name": "Câble fictif"}
    fields.update(overrides)
    return SupplyItem.objects.create(project=project, **fields)


def make_inventory_item(name: str = "Vis fictive") -> models.Model:
    """Insert a fictitious inventory item, its inventory and category included.

    Models are looked up by ``apps.get_model()``: ``projects`` imports nothing
    from ``inventory`` before ticket 014 (guard of ``test_models.py``).
    """
    inventory = apps.get_model("inventory", "Inventory").objects.get_or_create(
        slug="atelier-fictif", defaults={"name": "Atelier fictif"}
    )[0]
    category = apps.get_model("inventory", "ItemCategory").objects.get_or_create(
        slug="visserie-fictive", defaults={"name": "Visserie fictive"}
    )[0]
    return apps.get_model("inventory", "InventoryItem").objects.create(
        name=name, inventory=inventory, category=category, bin_code="A-1-1"
    )
