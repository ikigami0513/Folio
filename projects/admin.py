"""Unfold admin of the projects (docs/ARCHITECTURE_MASTER.md section 8.3).

Every right is "Django permission AND role on the project" (section 8.2):
``projects/permissions.py`` reads the roles, the ``ModelAdmin`` methods add
the model permissions on top. Without an object (changelist, sidebar), only
the Django permission counts and ``get_queryset`` picks the projects the user
may read. Projects and memberships are written through
``projects/services/projects.py``, which keeps at least one ``OWNER``.

Objects attached to a project (tasks, sessions, decisions, links, supplies)
follow the role on their **parent project** (``ProjectChildAdminMixin``): any
member reads them, ``OWNER`` and ``EDITOR`` write them. No name of a project
the user is not a member of may appear, neither in a list filter nor in a
drop-down list.

This module never imports ``inventory`` (only ``projects/services/supplies.py``
does) nor ``budget``: the inventory item of a supply is read through the
relation, the stock is changed by the supplies service.
"""
import logging
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from django.contrib import admin, messages
from django.core.exceptions import NON_FIELD_ERRORS, PermissionDenied, ValidationError
from django.db.models import Count, ForeignKey, Q, QuerySet
from django.forms import BaseInlineFormSet, ModelChoiceField, ModelForm
from django.http import HttpRequest
from django.utils.formats import localize, number_format
from django.utils.html import format_html
from unfold.admin import ModelAdmin, TabularInline
from unfold.decorators import display

from projects.models import (
    ExternalLink,
    LinkType,
    Project,
    ProjectCategory,
    ProjectDecision,
    ProjectMembership,
    ProjectRole,
    ProjectStatus,
    SessionLog,
    SupplyItem,
    SupplyStatus,
    Task,
    TaskStatus,
)
from projects.permissions import (
    can_delete_project,
    can_edit_project,
    can_manage_members,
    can_view_project,
    get_accessible_projects,
    get_editable_projects,
)
from projects.services.projects import change_member_role, create_project, remove_member
from projects.services.sessions import log_session
from projects.services.supplies import (
    ZERO,
    consume_supply_from_inventory,
    create_supply,
    line_total,
)

logger = logging.getLogger(__name__)

TASK_STATUS_BADGES: dict[str, str] = {
    TaskStatus.TODO: "info",
    TaskStatus.IN_PROGRESS: "warning",
    # Any key outside Unfold's colours renders the neutral grey badge.
    TaskStatus.WAITING: "default",
    TaskStatus.DONE: "success",
}

SUPPLY_STATUS_BADGES: dict[str, str] = {
    SupplyStatus.TO_BUY: "warning",
    SupplyStatus.ORDERED: "info",
    SupplyStatus.RECEIVED: "success",
    SupplyStatus.TAKEN_FROM_STOCK: "primary",
}

SUPPLY_BUDGET_BADGES: dict[str, str] = {
    "over": "danger",
    "within": "success",
    # Any key outside Unfold's colours renders the neutral grey badge.
    "none": "default",
}


def format_euros(amount: Decimal) -> str:
    """French amount with two decimals and a non-breaking space: ``1 234,50 €``.

    Local to ``projects``: the same rule as ``budget/formatting.py``, which this
    app may not import (dependency graph, guarded by ``test_models.py``).
    """
    return f"{number_format(amount, decimal_pos=2)} €"


@admin.register(ProjectCategory)
class ProjectCategoryAdmin(ModelAdmin):
    """Domains of the projects; searched by name for the autocomplete of ``ProjectAdmin``."""

    list_display = ["name", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]


@admin.register(LinkType)
class LinkTypeAdmin(ModelAdmin):
    """Kinds of external links, completed by the household without a migration."""

    list_display = ["name", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]


class ProjectMembershipForm(ModelForm):
    """Membership row; the user of an existing row cannot change.

    Changing the user of a row would swap a member for another without going
    through ``remove_member()``. A disabled field ignores any posted value and
    keeps the stored one.
    """

    class Meta:
        model = ProjectMembership
        fields = ["user", "role"]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.pk is not None:
            self.fields["user"].disabled = True


class ProjectMembershipInline(TabularInline):
    """Members of a project and their roles, managed by an ``OWNER`` only.

    ``obj`` is the parent project in every permission method. Roles and
    removals are written by ``ProjectAdmin.save_formset``, through the services.
    """

    model = ProjectMembership
    form = ProjectMembershipForm
    extra = 0
    fields = ["user", "role", "joined_at"]
    readonly_fields = ["joined_at"]

    def get_queryset(self, request: HttpRequest) -> QuerySet[ProjectMembership]:
        """Read the users (named in each row) in the same query."""
        return super().get_queryset(request).select_related("user")

    def _manages(self, request: HttpRequest, obj: Project | None) -> bool:
        return obj is not None and can_manage_members(request.user, obj)

    def has_add_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        return super().has_add_permission(request, obj) and self._manages(request, obj)

    def has_change_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        return super().has_change_permission(request, obj) and self._manages(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        return super().has_delete_permission(request, obj) and self._manages(request, obj)

    def has_view_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        """``view`` or ``change`` of memberships, and any role on the project."""
        return super().has_view_permission(request, obj) and (
            obj is None or can_view_project(request.user, obj)
        )


class ExternalLinkInline(TabularInline):
    """Links of a project, written by its ``OWNER`` and ``EDITOR`` members.

    ``obj`` is the parent project in every permission method. ``created_by``
    is set by ``ProjectAdmin.save_formset`` on the new rows.
    """

    model = ExternalLink
    extra = 0
    fields = ["title", "url", "link_type", "task", "created_by"]
    readonly_fields = ["created_by"]

    def get_queryset(self, request: HttpRequest) -> QuerySet[ExternalLink]:
        """Read the objects named in each row (read-only rows) in the same query."""
        return super().get_queryset(request).select_related("task", "link_type", "created_by")

    def get_formset(
        self, request: HttpRequest, obj: Project | None = None, **kwargs: Any
    ) -> type[BaseInlineFormSet]:
        """Offer the tasks of this project only, never those of another project.

        The form class is built for this request, so narrowing its
        ``base_fields`` changes no other page; read-only rows have no field.
        """
        formset = super().get_formset(request, obj, **kwargs)
        task_field = formset.form.base_fields.get("task")
        if isinstance(task_field, ModelChoiceField):
            task_field.queryset = (
                Task.objects.filter(project=obj) if obj is not None else Task.objects.none()
            )
        return formset

    def _edits(self, request: HttpRequest, obj: Project | None) -> bool:
        return obj is not None and can_edit_project(request.user, obj)

    def has_add_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        return super().has_add_permission(request, obj) and self._edits(request, obj)

    def has_change_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        return super().has_change_permission(request, obj) and self._edits(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        return super().has_delete_permission(request, obj) and self._edits(request, obj)

    def has_view_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        """``view`` or ``change`` of links, and any role on the project."""
        return super().has_view_permission(request, obj) and (
            obj is None or can_view_project(request.user, obj)
        )


@admin.register(Project)
class ProjectAdmin(ModelAdmin):
    """Projects the user is a member of (all of them for a superuser)."""

    list_display = [
        "name",
        "category",
        "status_display",
        "next_action",
        "open_tasks_display",
        "supply_budget_display",
    ]
    list_filter = ["status", "category"]
    list_select_related = ["category"]
    search_fields = ["name", "next_action"]
    prepopulated_fields = {"slug": ("name",)}
    autocomplete_fields = ["category", "documents"]
    inlines = [ProjectMembershipInline, ExternalLinkInline]
    fields = [
        "name",
        "slug",
        "category",
        "status",
        "description",
        "next_action",
        "budget_limit",
        "target_date",
        "documents",
    ]

    def get_queryset(self, request: HttpRequest) -> QuerySet[Project]:
        """Accessible projects only, with their number of open tasks.

        A non-member gets nothing even with ``view_project``; the change page
        of a project outside this queryset redirects like a missing object,
        without naming it. The membership filter keeps one row per project
        (unique project + user), so counting tasks over the join stays exact;
        one query for the whole list.

        The supplies of the listed projects are read by one more query
        (``prefetch_related``), for the supply budget column, which sums them in
        Python: never an SQL ``Sum(quantity * price)``, which SQLite computes in
        floats, without the per-line rounding of ``line_total``.
        """
        queryset = (
            get_accessible_projects(request.user)
            .annotate(open_tasks=Count("tasks", filter=~Q(tasks__status=TaskStatus.DONE)))
            .prefetch_related("supplies")
        )
        ordering = self.get_ordering(request)
        if ordering:
            queryset = queryset.order_by(*ordering)
        return queryset

    def has_view_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        return super().has_view_permission(request, obj) and (
            obj is None or can_view_project(request.user, obj)
        )

    def has_change_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        return super().has_change_permission(request, obj) and (
            obj is None or can_edit_project(request.user, obj)
        )

    def has_delete_permission(self, request: HttpRequest, obj: Project | None = None) -> bool:
        return super().has_delete_permission(request, obj) and (
            obj is None or can_delete_project(request.user, obj)
        )

    def _check_deletable(self, request: HttpRequest, projects: Any) -> None:
        """Refuse the whole deletion as soon as one project is not the user's to delete.

        ``delete_selected`` only calls ``has_delete_permission(request)``,
        without an object, hence without the role.
        """
        for project in projects:
            if not can_delete_project(request.user, project):
                logger.warning(
                    "Deletion of project %s refused to user %s", project.pk, request.user.pk
                )
                raise PermissionDenied

    def get_deleted_objects(
        self, objs: Any, request: HttpRequest
    ) -> tuple[list[Any], dict[str, int], set[str], list[Any]]:
        """Checked here too: this also serves the confirmation page of the action."""
        self._check_deletable(request, objs)
        return super().get_deleted_objects(objs, request)

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[Project]) -> None:
        self._check_deletable(request, queryset)
        super().delete_queryset(request, queryset)

    def get_inlines(self, request: HttpRequest, obj: Project | None) -> list[type[TabularInline]]:
        """A project being added has no member yet: its creator becomes ``OWNER``."""
        return [] if obj is None else list(super().get_inlines(request, obj))

    def save_model(
        self, request: HttpRequest, obj: Project, form: ModelForm, change: bool
    ) -> None:
        """Add a project through ``create_project``, which makes its creator ``OWNER``.

        ``concrete_fields`` leaves ``documents`` out (refused by the service):
        ``save_related`` links them once the project exists. The admin keeps
        using ``obj`` afterwards (history entry, redirect), so it takes the
        state of the row the service inserted.
        """
        if change:
            super().save_model(request, obj, form, change)
            return
        values = {
            field.name: getattr(obj, field.name)
            for field in obj._meta.concrete_fields
            if field.name in form.cleaned_data
        }
        project = create_project(created_by=request.user, **values)
        obj.__dict__.update(project.__dict__)

    def save_formset(
        self, request: HttpRequest, form: ModelForm, formset: BaseInlineFormSet, change: bool
    ) -> None:
        if formset.model is ProjectMembership:
            self._save_memberships(request, formset)
        elif formset.model is ExternalLink:
            self._save_links(request, formset)
        else:
            super().save_formset(request, form, formset, change)

    def _save_links(self, request: HttpRequest, formset: BaseInlineFormSet) -> None:
        """Write the link rows, with the current user as author of the new ones."""
        for link in formset.save(commit=False):
            if link.pk is None:
                link.created_by = request.user
            link.save()
        # save(commit=False) deletes nothing itself.
        for link in formset.deleted_objects:
            link.delete()
        formset.save_m2m()

    def _save_memberships(self, request: HttpRequest, formset: BaseInlineFormSet) -> None:
        """Write the membership rows one by one, never by ``formset.save()``.

        Role changes and removals go through the services, which protect the
        last ``OWNER``; a refusal becomes an error message and the other rows
        are still written. Promotions to ``OWNER`` run first, then the other
        role changes, then removals: demoting the current owner in the same
        submission as promoting another one then succeeds. The formset lists
        are reset to what was really written, for the history entry.
        """
        # Writes nothing; fills new_objects, changed_objects and deleted_objects.
        # Its return value mixes changed and new rows: never save it as is.
        formset.save(commit=False)
        added: list[ProjectMembership] = []
        for membership in formset.new_objects:
            try:
                membership.full_clean()
            except ValidationError as error:
                self._refuse(request, membership, error)
                continue
            membership.save()
            added.append(membership)
        changed: list[tuple[ProjectMembership, list[str]]] = []
        ordered = sorted(
            formset.changed_objects, key=lambda pair: pair[0].role != ProjectRole.OWNER
        )
        for membership, fields in ordered:
            try:
                change_member_role(membership=membership, role=membership.role)
            except ValidationError as error:
                self._refuse(request, membership, error)
                continue
            changed.append((membership, fields))
        deleted: list[ProjectMembership] = []
        for membership in formset.deleted_objects:
            try:
                remove_member(membership=membership)
            except ValidationError as error:
                self._refuse(request, membership, error)
                continue
            deleted.append(membership)
        formset.new_objects = added
        formset.changed_objects = changed
        formset.deleted_objects = deleted

    def _refuse(
        self, request: HttpRequest, membership: ProjectMembership, error: ValidationError
    ) -> None:
        logger.warning(
            "Membership change on project %s refused: %s", membership.project_id, error.messages
        )
        self.message_user(
            request, f"{membership.user} : {' '.join(error.messages)}", messages.ERROR
        )

    @display(
        description="Statut",
        ordering="status",
        label={
            ProjectStatus.IDEA: "info",
            ProjectStatus.ACTIVE: "success",
            ProjectStatus.PAUSED: "warning",
            ProjectStatus.DONE: "primary",
            # Any key outside Unfold's colours renders the neutral grey badge.
            ProjectStatus.ARCHIVED: "default",
        },
    )
    def status_display(self, project: Project) -> tuple[str, str] | str:
        """Status as a badge; an empty string (a dash), never ``None``."""
        if not project.status:
            return ""
        return project.status, project.get_status_display()

    @display(description="Tâches ouvertes", ordering="open_tasks")
    def open_tasks_display(self, project: Project) -> int:
        """Tasks not ``DONE``, counted by the annotation of ``get_queryset``."""
        return project.open_tasks

    @display(description="Budget fournitures", label=SUPPLY_BUDGET_BADGES)
    def supply_budget_display(self, project: Project) -> tuple[str, str]:
        """Total of the supplies against the budget: ``120,00 € / 100,00 €``.

        Sums ``line_total`` over the supplies prefetched by ``get_queryset``
        (``project.supplies.all()`` reads that cache, no query per row); never
        ``project_supply_totals``, which runs one query per project. Red badge
        when strictly over budget (as ``SupplyTotals.is_over_budget``), grey
        total alone without a budget.
        """
        total = sum((line_total(supply) for supply in project.supplies.all()), ZERO)
        if project.budget_limit is None:
            return "none", format_euros(total)
        key = "over" if total > project.budget_limit else "within"
        return key, f"{format_euros(total)} / {format_euros(project.budget_limit)}"


class ProjectChildAdminMixin:
    """Rights of an object attached to a project, decided by the parent project.

    Placed before ``ModelAdmin`` in the bases. Each right is "Django permission
    of the model AND role on ``obj.project``": any member reads, ``OWNER`` and
    ``EDITOR`` write. ``has_add_permission`` stays the Django permission alone:
    the ``project`` field then only offers the projects the user may edit.
    Holds nothing specific to one model.
    """

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        """Objects of the accessible projects only.

        ``project__in`` receives the queryset itself, so the filter is one SQL
        subquery, never a Python list of identifiers. An object outside it
        redirects like a missing one, without naming it.
        """
        return super().get_queryset(request).filter(  # type: ignore[misc]
            project__in=get_accessible_projects(request.user)
        )

    def has_view_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return super().has_view_permission(request, obj) and (  # type: ignore[misc]
            obj is None or can_view_project(request.user, obj.project)
        )

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return super().has_change_permission(request, obj) and (  # type: ignore[misc]
            obj is None or can_edit_project(request.user, obj.project)
        )

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return super().has_delete_permission(request, obj) and (  # type: ignore[misc]
            obj is None or can_edit_project(request.user, obj.project)
        )

    def get_readonly_fields(self, request: HttpRequest, obj: Any = None) -> list[str]:
        """Freeze ``project`` once the object exists (the add page keeps the field).

        Moving an object to another project would leave behind what hangs on
        it (a moved task keeps its links and supplies in the old project). A
        read-only field is left out of the form: a posted value is ignored.
        """
        fields = list(super().get_readonly_fields(request, obj))  # type: ignore[misc]
        if obj is not None and "project" not in fields:
            fields.append("project")
        return fields

    def formfield_for_foreignkey(
        self, db_field: ForeignKey, request: HttpRequest, **kwargs: Any
    ) -> ModelChoiceField | None:
        """Offer only the projects the user may edit (a ``VIEWER`` creates nothing)."""
        if db_field.name == "project":
            kwargs["queryset"] = get_editable_projects(request.user)
        return super().formfield_for_foreignkey(  # type: ignore[misc]
            db_field, request, **kwargs
        )

    def _check_editable(self, request: HttpRequest, objs: Iterable[Any]) -> None:
        """Refuse the whole deletion as soon as one object is not the user's to change.

        ``delete_selected`` only calls ``has_delete_permission(request)``,
        without an object, hence without the role. The role is read once per
        project.
        """
        editable: dict[int, bool] = {}
        for obj in objs:
            if obj.project_id not in editable:
                editable[obj.project_id] = can_edit_project(request.user, obj.project)
            if not editable[obj.project_id]:
                logger.warning(
                    "Deletion of %s %s refused to user %s",
                    obj._meta.model_name,
                    obj.pk,
                    request.user.pk,
                )
                raise PermissionDenied

    def get_deleted_objects(
        self, objs: Any, request: HttpRequest
    ) -> tuple[list[Any], dict[str, int], set[str], list[Any]]:
        """Checked here too: this also serves the confirmation page of the action."""
        self._check_editable(request, objs)
        return super().get_deleted_objects(objs, request)  # type: ignore[misc]

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[Any]) -> None:
        self._check_editable(request, queryset)
        super().delete_queryset(request, queryset)  # type: ignore[misc]


@admin.register(Task)
class TaskAdmin(ProjectChildAdminMixin, ModelAdmin):
    """Tasks of the accessible projects, with bulk status changes.

    The model form calls ``Task.clean()``: an assignee who is not a member of
    the project is refused under the ``assignee`` field.
    """

    list_display = [
        "title",
        "project",
        "status_display",
        "priority",
        "duration_bucket",
        "energy_level",
        "assignee",
        "due_date",
    ]
    # RelatedOnlyFieldListFilter lists the values found in get_queryset(): the
    # default filter would list every project and every user of the database.
    list_filter = [
        ("project", admin.RelatedOnlyFieldListFilter),
        "status",
        "duration_bucket",
        "energy_level",
        "priority",
        ("assignee", admin.RelatedOnlyFieldListFilter),
    ]
    list_select_related = ["project", "assignee"]
    search_fields = ["title", "description"]
    ordering = ["project__name", "pk"]
    autocomplete_fields = ["documents"]
    fields = [
        "project",
        "title",
        "description",
        "status",
        "priority",
        "duration_bucket",
        "energy_level",
        "assignee",
        "waiting_reason",
        "due_date",
        "completed_at",
        "documents",
    ]
    readonly_fields = ["completed_at"]
    actions = ["mark_done", "mark_in_progress", "mark_waiting"]

    @display(description="Statut", ordering="status", label=TASK_STATUS_BADGES)
    def status_display(self, task: Task) -> tuple[str, str] | str:
        """Status as a badge; an empty string (a dash), never ``None``."""
        if not task.status:
            return ""
        return task.status, task.get_status_display()

    @admin.action(description="Marquer comme terminée", permissions=["change"])
    def mark_done(self, request: HttpRequest, queryset: QuerySet[Task]) -> None:
        self._set_status(request, queryset, TaskStatus.DONE)

    @admin.action(description="Passer en En cours", permissions=["change"])
    def mark_in_progress(self, request: HttpRequest, queryset: QuerySet[Task]) -> None:
        self._set_status(request, queryset, TaskStatus.IN_PROGRESS)

    @admin.action(description="Passer en En attente", permissions=["change"])
    def mark_waiting(self, request: HttpRequest, queryset: QuerySet[Task]) -> None:
        self._set_status(request, queryset, TaskStatus.WAITING)

    def _set_status(self, request: HttpRequest, queryset: QuerySet[Task], status: str) -> None:
        """Change the status task by task, through ``save()``.

        Never ``queryset.update(status=...)``: it would bypass ``Task.save()``,
        which sets or clears ``completed_at``. The action only checks the
        Django permission (no object): tasks of a project the user only reads
        are skipped with a warning, the others are still changed.
        """
        editable: dict[int, bool] = {}
        changed = skipped = 0
        for task in queryset.select_related("project"):
            if task.project_id not in editable:
                editable[task.project_id] = can_edit_project(request.user, task.project)
            if not editable[task.project_id]:
                skipped += 1
                continue
            task.status = status
            task.save(update_fields=["status", "completed_at", "updated_at"])
            changed += 1
        label = TaskStatus(status).label
        if changed:
            self.message_user(
                request, f"{changed} tâche(s) passée(s) en « {label} ».", messages.SUCCESS
            )
        if skipped:
            logger.warning(
                "Status change of %s task(s) refused to user %s", skipped, request.user.pk
            )
            self.message_user(
                request,
                f"{skipped} tâche(s) ignorée(s) : vous ne pouvez pas modifier leur projet.",
                messages.WARNING,
            )


@admin.register(SessionLog)
class SessionLogAdmin(ProjectChildAdminMixin, ModelAdmin):
    """Work sessions; added through ``log_session()``, author set to the current user.

    ``next_step`` is the field of ``SessionLog`` itself: on addition, the
    service also copies it into ``project.next_action``. Changing it later
    leaves the project untouched (only a new session moves the next action).
    """

    list_display = ["date", "project", "author", "duration_minutes", "next_step"]
    list_filter = [("project", admin.RelatedOnlyFieldListFilter), "date"]
    list_select_related = ["project", "author"]
    search_fields = ["summary", "next_step"]
    fields = ["project", "date", "duration_minutes", "summary", "next_step", "author"]
    readonly_fields = ["author"]

    def save_model(
        self, request: HttpRequest, obj: SessionLog, form: ModelForm, change: bool
    ) -> None:
        """Add through ``log_session``; the admin keeps using ``obj`` afterwards."""
        if change:
            super().save_model(request, obj, form, change)
            return
        values = {
            field.name: getattr(obj, field.name)
            for field in obj._meta.concrete_fields
            if field.name in form.cleaned_data
        }
        session = log_session(author=request.user, **values)
        obj.__dict__.update(session.__dict__)


@admin.register(ProjectDecision)
class ProjectDecisionAdmin(ProjectChildAdminMixin, ModelAdmin):
    """Decisions of the accessible projects; author set to the current user."""

    list_display = ["title", "project", "status", "author", "created_at"]
    list_filter = [("project", admin.RelatedOnlyFieldListFilter), "status"]
    list_select_related = ["project", "author"]
    search_fields = ["title", "context", "decision"]
    ordering = ["-created_at", "-pk"]
    fields = ["project", "title", "status", "context", "decision", "author"]
    readonly_fields = ["author"]

    def save_model(
        self, request: HttpRequest, obj: ProjectDecision, form: ModelForm, change: bool
    ) -> None:
        if not change:
            obj.author = request.user
        super().save_model(request, obj, form, change)


@admin.register(ExternalLink)
class ExternalLinkAdmin(ProjectChildAdminMixin, ModelAdmin):
    """Links of the accessible projects; author set to the current user.

    ``ExternalLink.clean()`` refuses, under ``task``, a task of another project
    among those the user may edit.
    """

    list_display = ["title", "project", "task", "link_type", "url"]
    list_filter = [("project", admin.RelatedOnlyFieldListFilter), "link_type"]
    list_select_related = ["project", "task", "link_type"]
    search_fields = ["title", "url", "notes"]
    ordering = ["project__name", "pk"]
    fields = ["project", "task", "title", "url", "link_type", "notes", "created_by"]
    readonly_fields = ["created_by"]

    def formfield_for_foreignkey(
        self, db_field: ForeignKey, request: HttpRequest, **kwargs: Any
    ) -> ModelChoiceField | None:
        """Offer only the tasks of the projects the user may edit."""
        if db_field.name == "task":
            kwargs["queryset"] = Task.objects.filter(
                project__in=get_editable_projects(request.user)
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(
        self, request: HttpRequest, obj: ExternalLink, form: ModelForm, change: bool
    ) -> None:
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


class SupplyItemCreationForm(ModelForm):
    """Add form of a supply: the supply is created by ``create_supply()``.

    ``project`` and ``name`` are optional here: the service takes the project
    of the task and the name of the inventory item. A field that is not
    required and left empty is excluded from the model validation of the form,
    so nothing refuses it before the service runs.

    The service is called at the end of the validation (``_post_clean``), not in
    ``ModelAdmin.save_model``: the admin calls ``save_model`` once the form is
    valid and can no longer show an error, whereas a ``ValidationError`` of the
    service (neither project nor task, nor name nor item) must appear in the
    form with nothing written. The admin runs the whole POST in
    ``transaction.atomic()``; ``save()`` then returns the created supply.
    """

    class Meta:
        model = SupplyItem
        fields = "__all__"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for name in ("project", "name"):
            if name in self.fields:
                self.fields[name].required = False

    def _post_clean(self) -> None:
        super()._post_clean()
        if self.errors:
            return
        concrete = {field.name for field in SupplyItem._meta.concrete_fields}
        values = {
            name: value for name, value in self.cleaned_data.items() if name in concrete
        }
        try:
            self.instance = create_supply(**values)
        except ValidationError as error:
            self._add_service_error(error)

    def _add_service_error(self, error: ValidationError) -> None:
        """Show each message under its field, or above the form if the field is absent."""
        if not hasattr(error, "error_dict"):
            self.add_error(None, error)
            return
        for field, errors in error.error_dict.items():
            target = field if field in self.fields and field != NON_FIELD_ERRORS else None
            self.add_error(target, errors)


@admin.register(SupplyItem)
class SupplyItemAdmin(ProjectChildAdminMixin, ModelAdmin):
    """Supplies of the accessible projects, bought or taken from the inventory.

    ``TAKEN_FROM_STOCK`` is never offered: only the withdrawal action sets it,
    with its stock movement. Once withdrawn, ``status`` and ``inventory_item``
    are read-only (the movement points to that item); ``quantity`` stays
    editable, without touching the stock again.
    """

    list_display = [
        "name",
        "project",
        "quantity_display",
        "status_display",
        "stock_display",
        "supplier_display",
        "total_display",
    ]
    list_filter = [("project", admin.RelatedOnlyFieldListFilter), "status"]
    list_select_related = ["project", "inventory_item"]
    search_fields = ["name", "supplier_name", "notes"]
    ordering = ["project__name", "pk"]
    autocomplete_fields = ["inventory_item"]
    fields = [
        "project",
        "task",
        "inventory_item",
        "name",
        "quantity",
        "unit",
        "estimated_unit_price",
        "actual_unit_price",
        "status",
        "supplier_name",
        "supplier_url",
        "notes",
    ]
    actions = ["consume_from_inventory", "mark_ordered", "mark_received"]

    def get_form(
        self,
        request: HttpRequest,
        obj: SupplyItem | None = None,
        change: bool = False,
        **kwargs: Any,
    ) -> type[ModelForm]:
        """Creation form on the add page; ``TAKEN_FROM_STOCK`` left out of the status choices.

        The form class is built for this request, so narrowing the choices of
        its ``base_fields`` changes no other page.
        """
        if obj is None:
            kwargs["form"] = SupplyItemCreationForm
        form = super().get_form(request, obj, change, **kwargs)
        status_field = form.base_fields.get("status")
        if status_field is not None:
            status_field.choices = [
                choice
                for choice in status_field.choices
                if choice[0] != SupplyStatus.TAKEN_FROM_STOCK
            ]
        return form

    def get_readonly_fields(
        self, request: HttpRequest, obj: SupplyItem | None = None
    ) -> list[str]:
        """Also freeze ``status`` and ``inventory_item`` of a withdrawn supply."""
        fields = list(super().get_readonly_fields(request, obj))
        if obj is not None and obj.status == SupplyStatus.TAKEN_FROM_STOCK:
            fields += [name for name in ("status", "inventory_item") if name not in fields]
        return fields

    def formfield_for_foreignkey(
        self, db_field: ForeignKey, request: HttpRequest, **kwargs: Any
    ) -> ModelChoiceField | None:
        """Offer only the tasks of the projects the user may edit."""
        if db_field.name == "task":
            kwargs["queryset"] = Task.objects.filter(
                project__in=get_editable_projects(request.user)
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(
        self, request: HttpRequest, obj: SupplyItem, form: ModelForm, change: bool
    ) -> None:
        """On the add page the supply already exists: ``SupplyItemCreationForm`` created it."""
        if change:
            super().save_model(request, obj, form, change)

    def has_consume_permission(self, request: HttpRequest) -> bool:
        """Withdrawing changes the supply and the stock of an inventory item."""
        return self.has_change_permission(request) and request.user.has_perm(
            "inventory.change_inventoryitem"
        )

    @display(description="Quantité", ordering="quantity")
    def quantity_display(self, supply: SupplyItem) -> str:
        return f"{localize(supply.quantity)} {supply.unit}".strip()

    @display(description="Statut", ordering="status", label=SUPPLY_STATUS_BADGES)
    def status_display(self, supply: SupplyItem) -> tuple[str, str] | str:
        """Status as a badge; an empty string (a dash), never ``None``."""
        if not supply.status:
            return ""
        return supply.status, supply.get_status_display()

    @display(description="Stock disponible")
    def stock_display(self, supply: SupplyItem) -> str:
        """Stock of the linked item, read with the row (``list_select_related``)."""
        item = supply.inventory_item
        if item is None:
            return self.get_empty_value_display()
        return f"{localize(item.quantity)} {item.unit}".strip()

    @display(description="Fournisseur", ordering="supplier_name")
    def supplier_display(self, supply: SupplyItem) -> str:
        """Supplier name, as a link opening in a new tab when a URL is known."""
        if supply.supplier_url:
            return format_html(
                '<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>',
                supply.supplier_url,
                supply.supplier_name or supply.supplier_url,
            )
        return supply.supplier_name or self.get_empty_value_display()

    @display(description="Total")
    def total_display(self, supply: SupplyItem) -> str:
        return format_euros(line_total(supply))

    def _editable_rows(
        self, request: HttpRequest, queryset: QuerySet[SupplyItem]
    ) -> list[SupplyItem]:
        """Selected supplies of the projects the user may edit, the others reported.

        An action only checks the Django permission (no object): supplies of a
        project the user only reads are skipped with a warning. The role is
        read once per project.
        """
        editable: dict[int, bool] = {}
        rows: list[SupplyItem] = []
        skipped = 0
        for supply in queryset.select_related("project"):
            if supply.project_id not in editable:
                editable[supply.project_id] = can_edit_project(request.user, supply.project)
            if editable[supply.project_id]:
                rows.append(supply)
            else:
                skipped += 1
        if skipped:
            logger.warning(
                "Action on %s supply(ies) refused to user %s", skipped, request.user.pk
            )
            self.message_user(
                request,
                f"{skipped} fourniture(s) ignorée(s) : vous ne pouvez pas modifier leur projet.",
                messages.WARNING,
            )
        return rows

    @admin.action(description="Prélever dans l'inventaire (Stock)", permissions=["consume"])
    def consume_from_inventory(
        self, request: HttpRequest, queryset: QuerySet[SupplyItem]
    ) -> None:
        """Withdraw each supply through the service; a refusal blocks no other line."""
        done = 0
        for supply in self._editable_rows(request, queryset):
            try:
                consume_supply_from_inventory(supply.pk, request.user)
            except ValidationError as error:
                logger.info("Withdrawal of supply %s refused: %s", supply.pk, error.messages)
                self.message_user(
                    request, f"{supply} : {' '.join(error.messages)}", messages.ERROR
                )
                continue
            done += 1
        if done:
            self.message_user(
                request,
                f"{done} fourniture(s) prélevée(s) dans l'inventaire.",
                messages.SUCCESS,
            )

    @admin.action(description="Marquer comme Commandé", permissions=["change"])
    def mark_ordered(self, request: HttpRequest, queryset: QuerySet[SupplyItem]) -> None:
        self._set_status(request, queryset, SupplyStatus.ORDERED)

    @admin.action(description="Marquer comme Reçu", permissions=["change"])
    def mark_received(self, request: HttpRequest, queryset: QuerySet[SupplyItem]) -> None:
        self._set_status(request, queryset, SupplyStatus.RECEIVED)

    def _set_status(
        self, request: HttpRequest, queryset: QuerySet[SupplyItem], status: str
    ) -> None:
        """Change the status line by line; a withdrawn supply keeps ``TAKEN_FROM_STOCK``.

        Moving it back to "Commandé" or "Reçu" would hide that its stock
        movement exists, and a new withdrawal would take the stock twice.
        """
        changed = taken = 0
        for supply in self._editable_rows(request, queryset):
            if supply.status == SupplyStatus.TAKEN_FROM_STOCK:
                taken += 1
                continue
            supply.status = status
            # auto_now only writes "updated_at" if it is listed here.
            supply.save(update_fields=["status", "updated_at"])
            changed += 1
        label = SupplyStatus(status).label
        if changed:
            self.message_user(
                request, f"{changed} fourniture(s) passée(s) en « {label} ».", messages.SUCCESS
            )
        if taken:
            self.message_user(
                request,
                f"{taken} fourniture(s) ignorée(s) : déjà prise(s) dans le stock.",
                messages.WARNING,
            )
