"""Per-project access rights, decided by the member's role only.

Division of work with the admin (docs/ARCHITECTURE_MASTER.md section 8.2):
this module reads roles only, never Django model permissions
(``projects.view_project``...) nor ``is_staff``. The admin entry point
(``admin_view``) already checks ``is_staff``, and each ``ModelAdmin`` combines
"Django permission AND role", for example ``has_change_permission`` =
``change_project`` and ``can_edit_project``.

Every function applies the same order: inactive user (``AnonymousUser``
included, whose ``is_active`` is ``False``) → no access, without any query;
then superuser → full access, without any query; then the role read from the
database at each call, never cached on an instance. An inactive superuser has
no access. Read only: nothing here writes to the database.
"""
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.db.models import QuerySet

from projects.models import Project, ProjectMembership, ProjectRole

AnyUser = AbstractBaseUser | AnonymousUser

EDITING_ROLES: tuple[str, ...] = (ProjectRole.OWNER, ProjectRole.EDITOR)


def _is_inactive(user: AnyUser) -> bool:
    """Whether the user gets no access at all (anonymous or deactivated)."""
    return not getattr(user, "is_active", False)


def _is_superuser(user: AnyUser) -> bool:
    return bool(getattr(user, "is_superuser", False))


def get_role(user: AnyUser, project: Project) -> str | None:
    """Return the stored role of the user in the project, or ``None``.

    ``None`` for a non-member or an inactive user (no query then). The
    superuser status is ignored: this is the real membership role. One query
    at most, so a role changed meanwhile is always seen.
    """
    if _is_inactive(user):
        return None
    return (
        ProjectMembership.objects.filter(project_id=project.pk, user_id=user.pk)
        .values_list("role", flat=True)
        .first()
    )


def _has_role(user: AnyUser, project: Project, roles: tuple[str, ...]) -> bool:
    """Shared order of the checks: inactive, superuser, then the stored role."""
    if _is_inactive(user):
        return False
    if _is_superuser(user):
        return True
    return get_role(user, project) in roles


def can_view_project(user: AnyUser, project: Project) -> bool:
    """Any member may read the project and its attached objects."""
    return _has_role(user, project, tuple(ProjectRole.values))


def can_edit_project(user: AnyUser, project: Project) -> bool:
    """``OWNER`` and ``EDITOR`` may change the project and its objects."""
    return _has_role(user, project, EDITING_ROLES)


def can_manage_members(user: AnyUser, project: Project) -> bool:
    """Only an ``OWNER`` may add, change or remove memberships."""
    return _has_role(user, project, (ProjectRole.OWNER,))


def can_delete_project(user: AnyUser, project: Project) -> bool:
    """Only an ``OWNER`` may delete the project.

    Kept apart from ``can_manage_members`` although the rule is the same
    today: the two rights may diverge without changing their callers.
    """
    return _has_role(user, project, (ProjectRole.OWNER,))


def _projects_with_role(user: AnyUser, roles: tuple[str, ...]) -> QuerySet[Project]:
    """Lazy queryset of the projects where the user holds one of the roles.

    User and role are filtered in a single ``filter()``: two chained
    ``filter()`` calls on a multi-valued relation make two independent joins,
    and would keep a project where the user is ``VIEWER`` because another
    member is ``EDITOR``. No ``distinct()``: the unique constraint on project
    + user yields at most one row per project.
    """
    if _is_inactive(user):
        return Project.objects.none()
    if _is_superuser(user):
        return Project.objects.all()
    return Project.objects.filter(memberships__user=user, memberships__role__in=roles)


def get_accessible_projects(user: AnyUser) -> QuerySet[Project]:
    """Projects the user may read (for ``get_queryset()``, choice lists...)."""
    return _projects_with_role(user, tuple(ProjectRole.values))


def get_editable_projects(user: AnyUser) -> QuerySet[Project]:
    """Projects the user may change (for ``formfield_for_foreignkey()``...)."""
    return _projects_with_role(user, EDITING_ROLES)
