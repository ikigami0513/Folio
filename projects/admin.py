"""Unfold admin of the projects (docs/ARCHITECTURE_MASTER.md section 8.3).

Every right is "Django permission AND role on the project" (section 8.2):
``projects/permissions.py`` reads the roles, the ``ModelAdmin`` methods add
the model permissions on top. Without an object (changelist, sidebar), only
the Django permission counts and ``get_queryset`` picks the projects the user
may read. Projects and memberships are written through
``projects/services/projects.py``, which keeps at least one ``OWNER``.
"""
import logging
from typing import Any

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q, QuerySet
from django.forms import BaseInlineFormSet, ModelForm
from django.http import HttpRequest
from unfold.admin import ModelAdmin, TabularInline
from unfold.decorators import display

from projects.models import (
    LinkType,
    Project,
    ProjectCategory,
    ProjectMembership,
    ProjectRole,
    ProjectStatus,
    TaskStatus,
)
from projects.permissions import (
    can_delete_project,
    can_edit_project,
    can_manage_members,
    can_view_project,
    get_accessible_projects,
)
from projects.services.projects import change_member_role, create_project, remove_member

logger = logging.getLogger(__name__)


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


@admin.register(Project)
class ProjectAdmin(ModelAdmin):
    """Projects the user is a member of (all of them for a superuser)."""

    list_display = ["name", "category", "status_display", "next_action", "open_tasks_display"]
    list_filter = ["status", "category"]
    list_select_related = ["category"]
    search_fields = ["name", "next_action"]
    prepopulated_fields = {"slug": ("name",)}
    autocomplete_fields = ["category", "documents"]
    inlines = [ProjectMembershipInline]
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
        else:
            super().save_formset(request, form, formset, change)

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
