"""Sidebar menu of the Unfold admin (docs/ARCHITECTURE_MASTER.md section 9).

Unfold replaces its automatic list of apps as soon as
``UNFOLD["SIDEBAR"]["navigation"]`` is not empty: every page of the suite is
listed here, by hand. ``settings.py`` names this function by its import path;
Unfold calls it with the request on each page, so URLs are reversed only once
the URL configuration is loaded.
"""
from collections.abc import Callable
from typing import Any

from django.http import HttpRequest
from django.urls import reverse

PermissionCheck = Callable[[HttpRequest], bool]


def _can(permission: str) -> PermissionCheck:
    """Show an entry only to users holding the permission (the page would answer 403).

    Unfold expects a callable taking the request: a plain boolean is read as
    "no permission".
    """

    def check(request: HttpRequest) -> bool:
        return request.user.has_perm(permission)

    return check


def _can_view(app_label: str, model_name: str) -> PermissionCheck:
    """Same rule as the admin's changelist: the view or the change permission opens it."""

    def check(request: HttpRequest) -> bool:
        return request.user.has_perm(f"{app_label}.view_{model_name}") or request.user.has_perm(
            f"{app_label}.change_{model_name}"
        )

    return check


def _model_entry(title: str, icon: str, app_label: str, model_name: str) -> dict[str, Any]:
    """Entry linking to the changelist of a model, shown to users who may open it."""
    return {
        "title": title,
        "icon": icon,
        "link": reverse(f"admin:{app_label}_{model_name}_changelist"),
        "permission": _can_view(app_label, model_name),
    }


def sidebar_navigation(request: HttpRequest) -> list[dict[str, Any]]:
    """Groups and entries of the sidebar, in the order of the architecture document.

    Unfold marks an entry active when its URL is contained in the current one:
    the transfer page (``/admin/budget/transaction/internal-transfer/``) would
    also light up "Transactions". Both entries therefore state ``active``
    themselves.
    """
    transactions = _model_entry("Transactions", "receipt_long", "budget", "transaction")
    transfer_link = reverse("admin:budget_transaction_internal_transfer")
    on_transfer_page = request.path.startswith(transfer_link)
    transactions["active"] = (
        request.path.startswith(transactions["link"]) and not on_transfer_page
    )
    return [
        {
            "title": "Vue d'ensemble",
            "items": [
                {"title": "Tableau de bord", "icon": "dashboard", "link": reverse("admin:index")},
            ],
        },
        {
            "title": "Finances",
            "separator": True,
            "items": [
                transactions,
                {
                    "title": "Nouveau virement interne",
                    "icon": "sync_alt",
                    "link": transfer_link,
                    "active": on_transfer_page,
                    "permission": _can("budget.add_transaction"),
                },
                _model_entry("Charges fixes", "event_repeat", "budget", "recurringexpense"),
                _model_entry("Comptes bancaires", "account_balance", "budget", "bankaccount"),
                _model_entry("Membres du foyer", "group", "budget", "householdmember"),
                _model_entry("Catégories de dépense", "category", "budget", "expensecategory"),
                _model_entry("Types de revenu", "payments", "budget", "incometype"),
            ],
        },
        {
            "title": "Coffre documentaire",
            "separator": True,
            "items": [
                _model_entry("Documents", "folder", "documents", "document"),
                _model_entry("Étiquettes", "label", "documents", "documenttag"),
            ],
        },
        {
            "title": "Inventaire & Stock",
            "separator": True,
            "items": [
                _model_entry("Articles", "inventory_2", "inventory", "inventoryitem"),
                _model_entry("Mouvements de stock", "swap_vert", "inventory", "stockmovement"),
                _model_entry("Inventaires", "warehouse", "inventory", "inventory"),
                _model_entry("Catégories d'articles", "sell", "inventory", "itemcategory"),
            ],
        },
        {
            "title": "Projets & Chantiers",
            "separator": True,
            "items": [
                _model_entry("Projets", "construction", "projects", "project"),
                _model_entry("Tâches", "task_alt", "projects", "task"),
                _model_entry("Journal de séances", "history_edu", "projects", "sessionlog"),
                _model_entry("Décisions", "gavel", "projects", "projectdecision"),
                _model_entry("Liens externes", "open_in_new", "projects", "externallink"),
                _model_entry("Fournitures", "shopping_cart", "projects", "supplyitem"),
                _model_entry(
                    "Catégories de projets", "category", "projects", "projectcategory"
                ),
                _model_entry("Types de liens", "link", "projects", "linktype"),
            ],
        },
        {
            "title": "Administration",
            "separator": True,
            "items": [
                _model_entry("Utilisateurs", "person", "accounts", "user"),
                _model_entry("Groupes", "admin_panel_settings", "auth", "group"),
            ],
        },
    ]
