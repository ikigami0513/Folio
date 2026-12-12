"""Work session journal: log a session and carry its next step to the project.

No access control here, as in ``projects.py``: the admin checks rights (ticket
016) before calling. Errors are ``ValidationError`` with French messages.
"""
from typing import Any

from django.contrib.auth.models import AbstractUser
from django.db import transaction

from projects.models import Project, SessionLog


def log_session(
    *,
    project: Project,
    author: AbstractUser,
    summary: str,
    next_step: str = "",
    **fields: Any,
) -> SessionLog:
    """Create a ``SessionLog`` and, if ``next_step`` is given, copy it to the project.

    Both writes happen in one transaction: an invalid entry writes neither.
    The project is not read back: ``update_fields`` writes only ``next_action``
    and ``updated_at``, so no other column is overwritten from a stale instance,
    and the caller's instance stays up to date.
    """
    with transaction.atomic():
        session = SessionLog(
            project=project,
            author=author,
            summary=summary,
            next_step=next_step,
            **fields,
        )
        session.full_clean()
        session.save()
        if next_step:
            project.next_action = next_step
            project.save(update_fields=["next_action", "updated_at"])
    return session
