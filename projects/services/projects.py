"""Project creation and membership changes that keep at least one ``OWNER``.

These services hold no access control: who may manage members is decided by
``projects/permissions.py`` (ticket 010), before calling them. Errors are
``ValidationError`` with a French message, displayable as is in the admin.
"""
from typing import Any

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import transaction

from projects.models import Project, ProjectMembership, ProjectRole, Task

MEMBERSHIP_NOT_FOUND_MESSAGE = "Ce membre ne fait pas ou plus partie du projet."
LAST_OWNER_DEMOTION_MESSAGE = (
    "Impossible de changer le rôle du dernier propriétaire du projet : "
    "nommez d'abord un autre propriétaire."
)
LAST_OWNER_REMOVAL_MESSAGE = (
    "Impossible de retirer le dernier propriétaire du projet : "
    "nommez d'abord un autre propriétaire."
)
DOCUMENTS_NOT_ACCEPTED_MESSAGE = (
    "create_project() does not take documents: attach them once the project exists."
)


def create_project(*, created_by: AbstractUser, **fields: Any) -> Project:
    """Create a project and make its creator its first ``OWNER``.

    Both rows are written in one transaction: an invalid project (duplicate
    slug, missing category...) writes neither. ``documents`` is a many-to-many
    field, which needs a saved project: the caller attaches them afterwards.
    """
    if "documents" in fields:
        # A programming error, not a user input one.
        raise TypeError(DOCUMENTS_NOT_ACCEPTED_MESSAGE)
    with transaction.atomic():
        project = Project(**fields)
        project.full_clean()
        project.save()
        membership = ProjectMembership(
            project=project, user=created_by, role=ProjectRole.OWNER
        )
        membership.full_clean()
        membership.save()
    return project


def _locked_membership(membership: ProjectMembership) -> ProjectMembership:
    """Read the membership back by its key; to call inside ``atomic()``.

    The given instance may be stale (role changed or row deleted meanwhile):
    only the database row counts. ``select_for_update()`` does nothing under
    SQLite, where ``atomic()`` already takes the write lock
    (``transaction_mode = "IMMEDIATE"``).
    """
    try:
        return ProjectMembership.objects.select_for_update().get(pk=membership.pk)
    except ProjectMembership.DoesNotExist as error:
        raise ValidationError(MEMBERSHIP_NOT_FOUND_MESSAGE) from error


def _is_last_owner(membership: ProjectMembership) -> bool:
    """Whether this fresh membership is the only ``OWNER`` of its project."""
    if membership.role != ProjectRole.OWNER:
        return False
    return not (
        ProjectMembership.objects.filter(
            project_id=membership.project_id, role=ProjectRole.OWNER
        )
        .exclude(pk=membership.pk)
        .exists()
    )


def change_member_role(*, membership: ProjectMembership, role: str) -> ProjectMembership:
    """Give a new role to a member and return the updated membership.

    Promoting to, or keeping, ``OWNER`` is always accepted; demoting the last
    ``OWNER`` is refused. An unknown role is refused by ``full_clean()``.
    """
    with transaction.atomic():
        current = _locked_membership(membership)
        # Decided on the role read from the database, before assigning the new one.
        demotes_last_owner = role != ProjectRole.OWNER and _is_last_owner(current)
        current.role = role
        # Before the owner check: an unknown role gets its own message.
        current.full_clean()
        if demotes_last_owner:
            raise ValidationError(LAST_OWNER_DEMOTION_MESSAGE)
        current.save(update_fields=["role"])
    return current


def remove_member(*, membership: ProjectMembership) -> None:
    """Remove a member from a project; refused for its last ``OWNER``.

    The tasks of this project assigned to the member lose their assignee in
    the same transaction (open point 3, option A): ``Task.clean()`` would
    otherwise refuse them, their assignee being no longer a member. Tasks of
    the same user in other projects are untouched. ``update()`` skips
    ``Task.save()``, which only maintains ``completed_at``: unchanged here.

    Deleting the whole project stays possible (``CASCADE``): the rule only
    protects a project that goes on existing.
    """
    with transaction.atomic():
        current = _locked_membership(membership)
        if _is_last_owner(current):
            raise ValidationError(LAST_OWNER_REMOVAL_MESSAGE)
        Task.objects.filter(
            project_id=current.project_id, assignee_id=current.user_id
        ).update(assignee=None)
        current.delete()
