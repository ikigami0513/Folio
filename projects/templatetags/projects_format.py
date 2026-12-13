"""Template filters of the projects app: ``{% load projects_format %}``."""
from django import template

from projects.formatting import format_euros

register = template.Library()
register.filter("euros", format_euros)
