"""Unfold admin of the projects (docs/ARCHITECTURE_MASTER.md section 8.3).

Every right is "Django permission AND role on the project" (section 8.2):
``projects/permissions.py`` reads the roles, the ``ModelAdmin`` methods add
the model permissions on top. Without an object (changelist, sidebar), only
the Django permission counts and ``get_queryset`` picks the projects the user
may read. Projects and memberships are written through
``projects/services/projects.py``, which keeps at least one ``OWNER``.

Objects attached to a project (tasks, sessions, decisions, links) follow the
role on their **parent project** (``ProjectChildAdminMixin``): any member reads
them, ``OWNER`` and ``EDITOR`` write them. No name of a project the user is not
a member of may appear, neither in a list filter nor in a drop-down list.
"""
import logging
from collections.abc import Iterable
from typing import Any

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, ForeignKey, Q, QuerySet
from django.forms import BaseInlineFormSet, ModelChoiceField, ModelForm
from django.http import HttpRequest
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

logger = logging.getLogger(__name__)

TASK_STATUS_BADGES: dict[str, str] = {
    TaskStatus.TODO: "info",
    TaskStatus.IN_PROGRESS: "warning",
    # Any key outside Unfold's colours renders the neutral grey badge.
    TaskStatus.WAITING: "default",
    TaskStatus.DONE: "success",
}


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

    list_display = ["name", "category", "status_display", "next_action", "open_tasks_display"]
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
        """
        queryset = get_accessible_projects(request.user).annotate(
            open_tasks=Count("tasks", filter=~Q(tasks__status=TaskStatus.DONE))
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
