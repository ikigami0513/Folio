"""Home page of the admin: assembles each app's dashboard part, one tab per part.

Unfold calls the function named by ``UNFOLD["DASHBOARD_CALLBACK"]`` on the
admin index only, with the request and the page's context, then renders
``admin/index.html`` with the context it returns (docs/ARCHITECTURE_MASTER.md
section 9). Each app builds its own part, already filtered by its permissions;
this module only gathers them and picks the tab to show.

Tabs are chosen by the server (``?tab=<name>``): only the active part is
rendered, the state stays in the URL like ``?period=`` and ``?inventory=``, and
no JavaScript is needed.
"""
from dataclasses import dataclass
from typing import Any

from django.http import HttpRequest

from budget.dashboard import get_budget_dashboard_context
from inventory.services.dashboard import get_inventory_dashboard_context
from projects.services.dashboard import get_projects_dashboard_context

TAB_PARAMETER = "tab"


@dataclass(frozen=True)
class DashboardTab:
    """One possible tab: its ``?tab=`` value, its title, and the context key of its part."""

    name: str
    title: str
    context_key: str


# Display order; the first one available is the default tab.
TABS = (
    DashboardTab(name="finances", title="Finances", context_key="budget_dashboard"),
    DashboardTab(name="inventory", title="Inventaire", context_key="inventory_dashboard"),
    DashboardTab(name="projects", title="Projets", context_key="projects_dashboard"),
)


def _tab_link(request: HttpRequest, name: str) -> str:
    """Query string of the current page with only ``tab`` changed.

    The other parameters (``period``, ``inventory``, ``duration``, ``energy``,
    ``mine``) are kept, so switching tabs
    and back never loses a choice. The template escapes the result.
    """
    query = request.GET.copy()
    query[TAB_PARAMETER] = name
    return f"?{query.urlencode()}"


def dashboard_callback(request: HttpRequest, context: dict[str, Any]) -> dict[str, Any]:
    """Add every part the user may see, then ``tabs_list`` and ``active_tab``.

    A missing, unknown or unavailable ``?tab=`` falls back to the first tab
    available: the dashboard is the admin's home page and must always open.
    Without any part, nothing is added and Unfold's default dashboard is shown.
    """
    context.update(get_budget_dashboard_context(request))
    context.update(get_inventory_dashboard_context(request))
    context.update(get_projects_dashboard_context(request))

    available = [tab for tab in TABS if tab.context_key in context]
    if not available:
        return context
    requested = request.GET.get(TAB_PARAMETER)
    active = next((tab for tab in available if tab.name == requested), available[0])
    context["active_tab"] = active.name
    context["tabs_list"] = [
        {
            "title": tab.title,
            "link": _tab_link(request, tab.name),
            "active": tab is active,
            "has_permission": True,
        }
        for tab in available
    ]
    return context
