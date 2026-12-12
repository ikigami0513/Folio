"""Core of the projects app: categories, projects and their members.

``projects`` sits at the top of the dependency graph: it may import ``documents``
and ``inventory``, never ``budget`` (docs/ARCHITECTURE_MASTER.md section 3).
Projects and memberships are created and changed through
``projects/services/projects.py``, which keeps at least one ``OWNER`` per project.
"""
from django.conf import settings
from django.db import models


class ProjectCategory(models.Model):
    """Domain of a project (dev, homelab, works, electronics...)."""

    name = models.CharField("nom", max_length=80, unique=True)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        verbose_name = "catégorie de projets"
        verbose_name_plural = "catégories de projets"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ProjectStatus(models.TextChoices):
    """Life cycle of a project."""

    IDEA = "IDEA", "Idée"
    ACTIVE = "ACTIVE", "En cours"
    PAUSED = "PAUSED", "En pause"
    DONE = "DONE", "Terminé"
    ARCHIVED = "ARCHIVED", "Archivé"


class Project(models.Model):
    """A personal project shared between some members of the household.

    ``category`` is ``PROTECT``: removing a category must never erase projects.
    """

    name = models.CharField("nom", max_length=150)
    # Typed by the caller: no automatic generation (ticket 009).
    slug = models.SlugField("identifiant", max_length=160, unique=True)
    category = models.ForeignKey(
        ProjectCategory,
        on_delete=models.PROTECT,
        related_name="projects",
        verbose_name="catégorie",
    )
    status = models.CharField(
        "statut", max_length=10, choices=ProjectStatus, default=ProjectStatus.ACTIVE
    )
    description = models.TextField("description", blank=True)
    next_action = models.CharField("prochaine action", max_length=255, blank=True)
    budget_limit = models.DecimalField(
        "budget maximum", max_digits=10, decimal_places=2, null=True, blank=True
    )
    target_date = models.DateField("date cible", null=True, blank=True)
    documents = models.ManyToManyField(
        "documents.Document", blank=True, related_name="projects", verbose_name="documents"
    )
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("modifié le", auto_now=True)

    class Meta:
        verbose_name = "projet"
        verbose_name_plural = "projets"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ProjectRole(models.TextChoices):
    """Role of a member in a project; rights are defined in ``permissions.py``."""

    OWNER = "OWNER", "Propriétaire"
    EDITOR = "EDITOR", "Éditeur"
    VIEWER = "VIEWER", "Lecteur"


class ProjectMembership(models.Model):
    """Link between a user and a project, with their role.

    Never change the role of an ``OWNER`` or delete a membership directly: go
    through ``change_member_role()`` / ``remove_member()``, which refuse to leave
    a project without an ``OWNER``. Deleting the project itself cascades here.
    """

    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="memberships", verbose_name="projet"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="project_memberships",
        verbose_name="utilisateur",
    )
    role = models.CharField(
        "rôle", max_length=10, choices=ProjectRole, default=ProjectRole.EDITOR
    )
    joined_at = models.DateTimeField("membre depuis le", auto_now_add=True)

    class Meta:
        verbose_name = "membre du projet"
        verbose_name_plural = "membres du projet"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "user"],
                name="projects_membership_unique_user",
                violation_error_message="Cet utilisateur est déjà membre de ce projet.",
            )
        ]

    def __str__(self) -> str:
        return f"{self.user} — {self.project} ({self.get_role_display()})"
