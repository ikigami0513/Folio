"""Projects part of the admin dashboard (docs/ARCHITECTURE_MASTER.md section 8.3).

``get_projects_dashboard_context(request)`` gathers the four blocks of the
Projects section: active project cards, "what to do now", supplies to buy and
waiting tasks. Everything is limited to ``get_accessible_projects(request.user)``
and to the ``ACTIVE`` projects; nothing is written. ``config/dashboard.py`` will
assemble it with the other apps' parts (ticket 019).

Each block also requires the Django permission (``view`` or ``change``) of its
model, as every admin right of ``projects`` (role AND Django permission, section
8.2): without it the block is ``None`` and its table is not even queried. ``None``
(hidden) is distinct from an empty tuple (nothing to show).

The number of queries is fixed, whatever the number of projects: task counts
and the last session date are computed by the projects query itself, supplies
are prefetched with their inventory item (the stock is read through the
relation, without importing ``inventory``), and each task list is one query.
"""
import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from django.db.models import (
    Case,
    Count,
    F,
    IntegerField,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
    Subquery,
    Value,
    When,
)
from django.http import HttpRequest

from projects.models import (
    DurationBucket,
    EnergyLevel,
    Project,
    ProjectStatus,
    SessionLog,
    SupplyItem,
    SupplyStatus,
    Task,
    TaskPriority,
    TaskStatus,
)
from projects.permissions import get_accessible_projects
from projects.services.supplies import ZERO, line_total

logger = logging.getLogger(__name__)

NEXT_TASKS_LIMIT = 15
MINE_VALUE = "1"
OPEN_TASK_STATUSES: tuple[str, ...] = (TaskStatus.TODO, TaskStatus.IN_PROGRESS)

# ``priority`` is stored as text: ``order_by("-priority")`` would sort it
# alphabetically (MEDIUM, LOW, HIGH). An explicit rank sorts it by meaning.
PRIORITY_RANK = Case(
    When(priority=TaskPriority.HIGH, then=Value(3)),
    When(priority=TaskPriority.MEDIUM, then=Value(2)),
    When(priority=TaskPriority.LOW, then=Value(1)),
    default=Value(0),
    output_field=IntegerField(),
)


@dataclass(frozen=True)
class TaskFilters:
    """Filters of the "what to do now?" block, as read from ``request.GET``.

    ``invalid`` names the parameters whose value was refused (then ignored), so
    the page can say so; the dashboard is the admin home page and must open.
    """

    duration: str | None
    energy: str | None
    mine: bool
    invalid: tuple[str, ...]


def dashboard_filters(params: Any) -> TaskFilters:
    """Read and validate ``duration``, ``energy`` and ``mine`` from a ``QueryDict``.

    Missing or empty: no filter. A value outside the choices (``mine`` accepts
    ``1`` only): no filter either, and the parameter is listed in ``invalid``.
    """
    invalid: list[str] = []

    def choice(name: str, allowed: list[str]) -> str | None:
        raw = params.get(name)
        if not raw:
            return None
        if raw in allowed:
            return raw
        invalid.append(name)
        return None

    duration = choice("duration", DurationBucket.values)
    energy = choice("energy", EnergyLevel.values)
    mine = choice("mine", [MINE_VALUE]) == MINE_VALUE
    if invalid:
        logger.info("Dashboard task filters refused and ignored: %s", ", ".join(invalid))
    return TaskFilters(duration=duration, energy=energy, mine=mine, invalid=tuple(invalid))


@dataclass(frozen=True)
class ProjectCard:
    """One active project card.

    Each figure is ``None`` when its block is hidden by a missing permission:
    ``done_tasks`` / ``total_tasks`` (tasks), ``last_session_date`` (sessions,
    also ``None`` without any session), ``supply_total`` / ``to_buy_count``
    (supplies). ``is_over_budget`` is also ``None`` without a budget.
    """

    project: Project
    last_session_date: date | None
    done_tasks: int | None
    total_tasks: int | None
    supply_total: Decimal | None
    to_buy_count: int | None

    @property
    def is_over_budget(self) -> bool | None:
        """Strict rule of ``SupplyTotals``: spending exactly the budget is no overrun."""
        if self.supply_total is None or self.project.budget_limit is None:
            return None
        return self.supply_total > self.project.budget_limit


@dataclass(frozen=True)
class SupplyToBuyRow:
    """A ``TO_BUY`` supply, and whether the linked item already covers it.

    ``in_stock`` is ``None`` without a linked item; otherwise true when the item
    is active and holds at least the quantity needed.
    """

    supply: SupplyItem
    in_stock: bool | None


@dataclass(frozen=True)
class ProjectsDashboard:
    """Everything the Projects section of the dashboard shows.

    ``next_tasks`` and ``waiting_tasks`` are ``None`` without ``can_view_tasks``,
    ``supplies_to_buy`` is ``None`` without ``can_view_supplies``.
    """

    filters: TaskFilters
    can_view_tasks: bool
    can_view_supplies: bool
    can_view_sessions: bool
    active_projects: tuple[ProjectCard, ...]
    next_tasks: tuple[Task, ...] | None
    supplies_to_buy: tuple[SupplyToBuyRow, ...] | None
    waiting_tasks: tuple[Task, ...] | None

    @property
    def invalid_filters(self) -> tuple[str, ...]:
        """Parameters of ``request.GET`` refused and ignored."""
        return self.filters.invalid


def _can(request: HttpRequest, model: str) -> bool:
    """Same rule as the sidebar entries: view or change permission."""
    user = request.user
    return user.has_perm(f"projects.view_{model}") or user.has_perm(
        f"projects.change_{model}"
    )


def _in_stock(supply: SupplyItem) -> bool | None:
    item = supply.inventory_item
    if item is None:
        return None
    return item.is_active and item.quantity >= supply.quantity


def _active_projects(request: HttpRequest) -> QuerySet[Project]:
    """Active projects the user may read; lazy, also used as a subquery."""
    return get_accessible_projects(request.user).filter(status=ProjectStatus.ACTIVE)


def _cards_queryset(
    request: HttpRequest, can_view_tasks: bool, can_view_supplies: bool, can_view_sessions: bool
) -> QuerySet[Project]:
    """Active projects with only the figures the user may see.

    Task counts by ``Count``: ``get_accessible_projects`` joins at most one
    membership per project (unique project + user), so the join does not
    multiply the tasks. The last session date is a correlated subquery. The
    supplies come in one more query, with their item, for the budget alert and
    the supplies block: summed in Python by ``line_total``, never by ``Sum``.
    """
    projects = _active_projects(request).select_related("category").order_by("name", "pk")
    if can_view_tasks:
        projects = projects.annotate(
            total_tasks=Count("tasks"),
            done_tasks=Count("tasks", filter=Q(tasks__status=TaskStatus.DONE)),
        )
    if can_view_sessions:
        last_session = SessionLog.objects.filter(project=OuterRef("pk")).order_by(
            "-date", "-pk"
        )
        projects = projects.annotate(
            last_session_date=Subquery(last_session.values("date")[:1])
        )
    if can_view_supplies:
        projects = projects.prefetch_related(
            Prefetch(
                "supplies",
                queryset=SupplyItem.objects.select_related("inventory_item").order_by("pk"),
            )
        )
    return projects


def _card(
    project: Project, can_view_tasks: bool, can_view_supplies: bool, can_view_sessions: bool
) -> ProjectCard:
    supply_total: Decimal | None = None
    to_buy_count: int | None = None
    if can_view_supplies:
        supplies = project.supplies.all()
        supply_total = sum((line_total(supply) for supply in supplies), ZERO)
        to_buy_count = sum(1 for supply in supplies if supply.status == SupplyStatus.TO_BUY)
    return ProjectCard(
        project=project,
        last_session_date=project.last_session_date if can_view_sessions else None,
        done_tasks=project.done_tasks if can_view_tasks else None,
        total_tasks=project.total_tasks if can_view_tasks else None,
        supply_total=supply_total,
        to_buy_count=to_buy_count,
    )


def _next_tasks(request: HttpRequest, filters: TaskFilters) -> tuple[Task, ...]:
    """Open tasks of the active projects: priority, then due date (empty last), then pk."""
    tasks = Task.objects.filter(
        project__in=_active_projects(request), status__in=OPEN_TASK_STATUSES
    )
    if filters.duration:
        tasks = tasks.filter(duration_bucket=filters.duration)
    if filters.energy:
        tasks = tasks.filter(energy_level=filters.energy)
    if filters.mine:
        tasks = tasks.filter(assignee_id=request.user.pk)
    return tuple(
        tasks.select_related("project", "assignee")
        .annotate(priority_rank=PRIORITY_RANK)
        .order_by("-priority_rank", F("due_date").asc(nulls_last=True), "pk")[
            :NEXT_TASKS_LIMIT
        ]
    )


def _waiting_tasks(request: HttpRequest) -> tuple[Task, ...]:
    return tuple(
        Task.objects.filter(project__in=_active_projects(request), status=TaskStatus.WAITING)
        .select_related("project", "assignee")
        .order_by("project__name", "project_id", "pk")
    )


def get_projects_dashboard_context(request: HttpRequest) -> dict[str, Any]:
    """Return ``{"projects_dashboard": ProjectsDashboard}``, or ``{}`` if the user may not see it.

    Shown to users who may open the projects (rule of the sidebar); each block
    then needs the permission of its own model.
    """
    if not _can(request, "project"):
        return {}
    filters = dashboard_filters(request.GET)
    can_view_tasks = _can(request, "task")
    can_view_supplies = _can(request, "supplyitem")
    can_view_sessions = _can(request, "sessionlog")

    projects = tuple(
        _cards_queryset(request, can_view_tasks, can_view_supplies, can_view_sessions)
    )
    cards = tuple(
        _card(project, can_view_tasks, can_view_supplies, can_view_sessions)
        for project in projects
    )
    supplies_to_buy: tuple[SupplyToBuyRow, ...] | None = None
    if can_view_supplies:
        # Read from the prefetched supplies: no query of its own, cards order.
        supplies_to_buy = tuple(
            SupplyToBuyRow(supply=supply, in_stock=_in_stock(supply))
            for project in projects
            for supply in project.supplies.all()
            if supply.status == SupplyStatus.TO_BUY
        )

    return {
        "projects_dashboard": ProjectsDashboard(
            filters=filters,
            can_view_tasks=can_view_tasks,
            can_view_supplies=can_view_supplies,
            can_view_sessions=can_view_sessions,
            active_projects=cards,
            next_tasks=_next_tasks(request, filters) if can_view_tasks else None,
            supplies_to_buy=supplies_to_buy,
            waiting_tasks=_waiting_tasks(request) if can_view_tasks else None,
        )
    }
