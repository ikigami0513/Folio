"""Template filters of the budget app: ``{% load budget_format %}``."""
from django import template

from budget.formatting import euros

register = template.Library()
register.filter("euros", euros)
