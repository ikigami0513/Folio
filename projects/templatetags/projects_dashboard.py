"""Choices of the "what to do now?" filters: ``{% load projects_dashboard %}``.

The selects of ``projects/dashboard.html`` list the same values as
``dashboard_filters`` accepts, read from the ``TextChoices`` themselves, so a
new choice appears in the form without touching the template.
"""
from django import template

from projects.models import DurationBucket, EnergyLevel

register = template.Library()

FILTER_LABELS: dict[str, str] = {"duration": "durée", "energy": "énergie", "mine": "mes tâches"}


@register.simple_tag
def duration_choices() -> list[tuple[str, str]]:
    """``(value, label)`` of every ``DurationBucket``."""
    return list(DurationBucket.choices)


@register.simple_tag
def energy_choices() -> list[tuple[str, str]]:
    """``(value, label)`` of every ``EnergyLevel``."""
    return list(EnergyLevel.choices)


@register.filter
def filter_labels(names: tuple[str, ...]) -> str:
    """French names of the refused filters, for the warning of the dashboard."""
    return ", ".join(FILTER_LABELS.get(name, name) for name in names)
