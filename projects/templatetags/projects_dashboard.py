"""Choices of the "what to do now?" filters: ``{% load projects_dashboard %}``.

The selects of ``projects/dashboard.html`` list the same values as
``dashboard_filters`` accepts, read from the ``TextChoices`` themselves, so a
new choice appears in the form without touching the template.
"""
from django import template

from projects.models import DurationBucket, EnergyLevel

register = template.Library()


@register.simple_tag
def duration_choices() -> list[tuple[str, str]]:
    """``(value, label)`` of every ``DurationBucket``."""
    return list(DurationBucket.choices)


@register.simple_tag
def energy_choices() -> list[tuple[str, str]]:
    """``(value, label)`` of every ``EnergyLevel``."""
    return list(EnergyLevel.choices)
