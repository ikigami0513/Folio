"""Home page of the admin: assembles each app's dashboard part.

Unfold calls the function named by ``UNFOLD["DASHBOARD_CALLBACK"]`` on the
admin index only, with the request and the page's context, then renders
``admin/index.html`` with the context it returns (docs/ARCHITECTURE_MASTER.md
section 9). Each app builds its own part; this module only gathers them.
"""
from typing import Any

from django.http import HttpRequest

from budget.dashboard import get_budget_dashboard_context


def dashboard_callback(request: HttpRequest, context: dict[str, Any]) -> dict[str, Any]:
    """Add the Finances part (later: inventory, projects) to the index context."""
    context.update(get_budget_dashboard_context(request))
    return context
