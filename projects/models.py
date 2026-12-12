"""Core of the projects app: categories, projects, members, tasks, journals, supplies.

``projects`` sits at the top of the dependency graph: it may import ``documents``
and ``inventory``, never ``budget`` (docs/ARCHITECTURE_MASTER.md section 3).
Projects and memberships are created and changed through
``projects/services/projects.py``, which keeps at least one ``OWNER`` per project.
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

BUDGET_LIMIT_NEGATIVE_MESSAGE = "Le budget maximum ne peut pas être négatif."
ASSIGNEE_NOT_MEMBER_MESSAGE = "Le responsable doit être membre du projet."
DURATION_NOT_POSITIVE_MESSAGE = "La durée doit être d’au moins une minute."
# Shared by every model linked both to a project and to one of its tasks
# (ExternalLink and SupplyItem).
TASK_OTHER_PROJECT_MESSAGE = "La tâche doit appartenir au projet."
QUANTITY_NOT_POSITIVE_MESSAGE = "La quantité doit être strictement positive."
UNIT_PRICE_NEGATIVE_MESSAGE = "Le prix unitaire ne peut pas être négatif."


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
    ``budget_limit`` is ``NULL`` (no budget) or ``>= 0``: checked by the field
    validator and, for writes that skip ``full_clean()``, by a ``CHECK`` constraint.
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
        "budget maximum",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(Decimal("0.00"), message=BUDGET_LIMIT_NEGATIVE_MESSAGE)
        ],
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
        constraints = [
            models.CheckConstraint(
                condition=Q(budget_limit__gte=Decimal("0.00"))
                | Q(budget_limit__isnull=True),
                name="project_budget_limit_not_negative",
                violation_error_message=BUDGET_LIMIT_NEGATIVE_MESSAGE,
            ),
        ]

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

    ``user`` is ``PROTECT``: deleting an account must never leave a project
    without an ``OWNER``. A user who leaves is deactivated, or first removed from
    each project by ``remove_member()``; accounts are not deleted.
    """

    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="memberships", verbose_name="projet"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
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


class TaskStatus(models.TextChoices):
    """Progress of a task; ``completed_at`` follows ``DONE`` (see ``Task.save()``)."""

    TODO = "TODO", "À faire"
    IN_PROGRESS = "IN_PROGRESS", "En cours"
    WAITING = "WAITING", "En attente"
    DONE = "DONE", "Terminée"


class TaskPriority(models.TextChoices):
    """Priority of a task (distinct from ``EnergyLevel``: different labels)."""

    LOW = "LOW", "Basse"
    MEDIUM = "MEDIUM", "Moyenne"
    HIGH = "HIGH", "Haute"


class EnergyLevel(models.TextChoices):
    """Energy a task requires, used to pick what to do now (ticket 019)."""

    LOW = "LOW", "Faible"
    MEDIUM = "MEDIUM", "Moyenne"
    HIGH = "HIGH", "Élevée"


class DurationBucket(models.TextChoices):
    """Estimated duration of a task.

    Stored values start with a digit, which is not a valid Python identifier,
    hence member names such as ``MIN_15``.
    """

    MIN_15 = "15M", "15 minutes"
    MIN_30 = "30M", "30 minutes"
    HOUR_1 = "1H", "1 heure"
    HOURS_2_PLUS = "2H_PLUS", "2 heures ou plus"


class Task(models.Model):
    """A unit of work in a project, optionally assigned to one of its members.

    ``completed_at`` is maintained by ``save()``: a ``QuerySet.update(status=...)``
    bypasses it, so status changes always go through ``save()``. ``save()`` does
    not call ``full_clean()``: the assignee check of ``clean()`` runs in the admin
    form (ticket 016) or in an explicit ``full_clean()``.
    """

    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="tasks", verbose_name="projet"
    )
    title = models.CharField("titre", max_length=200)
    description = models.TextField("description", blank=True)
    status = models.CharField(
        "statut", max_length=15, choices=TaskStatus, default=TaskStatus.TODO
    )
    priority = models.CharField(
        "priorité", max_length=10, choices=TaskPriority, default=TaskPriority.MEDIUM
    )
    duration_bucket = models.CharField(
        "durée estimée",
        max_length=10,
        choices=DurationBucket,
        default=DurationBucket.MIN_30,
    )
    energy_level = models.CharField(
        "énergie requise", max_length=10, choices=EnergyLevel, default=EnergyLevel.MEDIUM
    )
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_tasks",
        verbose_name="responsable",
    )
    waiting_reason = models.CharField("motif d'attente", max_length=255, blank=True)
    due_date = models.DateField("échéance", null=True, blank=True)
    completed_at = models.DateTimeField("terminée le", null=True, blank=True)
    documents = models.ManyToManyField(
        "documents.Document", blank=True, related_name="tasks", verbose_name="documents"
    )
    created_at = models.DateTimeField("créée le", auto_now_add=True)
    updated_at = models.DateTimeField("modifiée le", auto_now=True)

    class Meta:
        verbose_name = "tâche"
        verbose_name_plural = "tâches"
        # Views sort tasks themselves (tickets 016 and 018).
        ordering = ["pk"]

    def __str__(self) -> str:
        return self.title

    def clean(self) -> None:
        """Refuse an assignee who is not a member (any role) of the project.

        Identifiers are tested rather than ``self.project``, which raises
        ``RelatedObjectDoesNotExist`` on a task without a project; that case is
        reported by ``full_clean()`` on the ``project`` field itself.
        """
        super().clean()
        if self.assignee_id is None or self.project_id is None:
            return
        is_member = ProjectMembership.objects.filter(
            project_id=self.project_id, user_id=self.assignee_id
        ).exists()
        if not is_member:
            raise ValidationError({"assignee": ASSIGNEE_NOT_MEMBER_MESSAGE})

    def save(self, *args: object, **kwargs: object) -> None:
        """Keep ``completed_at`` in step with the status before writing.

        Set to ``timezone.now()`` when the task becomes ``DONE`` (kept on later
        saves while it stays ``DONE``), cleared as soon as it is reopened.
        """
        if self.status == TaskStatus.DONE:
            if self.completed_at is None:
                self.completed_at = timezone.now()
        else:
            self.completed_at = None
        super().save(*args, **kwargs)


class SessionLog(models.Model):
    """Journal entry of a work session on a project.

    ``duration_minutes`` is ``NULL`` (not noted) or ``>= 1``: a logged session has
    always lasted, and ``0`` would go unnoticed in a sum of time spent. Create
    entries through ``log_session()``, which also copies ``next_step`` into
    ``project.next_action``.
    """

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="session_logs",
        verbose_name="projet",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="project_session_logs",
        verbose_name="auteur",
    )
    # A reference to the function: evaluated for each new entry, not at import.
    date = models.DateField("date", default=timezone.localdate)
    duration_minutes = models.PositiveSmallIntegerField(
        "durée (minutes)",
        null=True,
        blank=True,
        validators=[MinValueValidator(1, message=DURATION_NOT_POSITIVE_MESSAGE)],
    )
    summary = models.TextField("résumé")
    next_step = models.CharField("prochaine étape", max_length=255, blank=True)
    created_at = models.DateTimeField("créée le", auto_now_add=True)

    class Meta:
        verbose_name = "session de travail"
        verbose_name_plural = "sessions de travail"
        # Most recent first: the dashboard shows the last session (ticket 018).
        ordering = ["-date", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(duration_minutes__gte=1) | Q(duration_minutes__isnull=True),
                name="sessionlog_duration_minutes_positive",
                violation_error_message=DURATION_NOT_POSITIVE_MESSAGE,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.project} — {self.date.isoformat()}"


class DecisionStatus(models.TextChoices):
    """State of a project decision."""

    PROPOSED = "PROPOSED", "Proposée"
    ACCEPTED = "ACCEPTED", "Acceptée"
    SUPERSEDED = "SUPERSEDED", "Remplacée"


class ProjectDecision(models.Model):
    """A decision taken (or proposed) on a project, with its context."""

    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="decisions", verbose_name="projet"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="project_decisions",
        verbose_name="auteur",
    )
    title = models.CharField("titre", max_length=200)
    status = models.CharField(
        "statut", max_length=15, choices=DecisionStatus, default=DecisionStatus.ACCEPTED
    )
    context = models.TextField("contexte", blank=True)
    decision = models.TextField("décision")
    created_at = models.DateTimeField("créée le", auto_now_add=True)
    updated_at = models.DateTimeField("modifiée le", auto_now=True)

    class Meta:
        verbose_name = "décision"
        verbose_name_plural = "décisions"
        # Views sort decisions themselves (ticket 016).
        ordering = ["pk"]

    def __str__(self) -> str:
        return self.title


class LinkType(models.Model):
    """Kind of external resource a link points to (repository, supplier...).

    A table rather than fixed choices: no code depends on a given type, and the
    household adds its own types from the admin without a migration.
    """

    name = models.CharField("nom", max_length=80, unique=True)
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "type de lien"
        verbose_name_plural = "types de liens"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ExternalLink(models.Model):
    """A URL useful to a project, optionally attached to one of its tasks.

    ``task`` is ``SET_NULL``: deleting a task keeps the link on the project.
    ``link_type`` is optional and ``PROTECT``: a type in use cannot be deleted,
    only deactivated.
    """

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="external_links",
        verbose_name="projet",
    )
    task = models.ForeignKey(
        Task,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="external_links",
        verbose_name="tâche",
    )
    title = models.CharField("titre", max_length=200)
    url = models.URLField("adresse", max_length=500)
    # PROTECT: removing a type in use must never erase links. Empty means
    # "not classified", which replaces the former "Autre" choice.
    link_type = models.ForeignKey(
        LinkType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="external_links",
        verbose_name="type de lien",
    )
    notes = models.TextField("notes", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="project_external_links",
        verbose_name="créé par",
    )
    created_at = models.DateTimeField("créé le", auto_now_add=True)

    class Meta:
        verbose_name = "lien externe"
        verbose_name_plural = "liens externes"
        # Views sort links themselves (ticket 016).
        ordering = ["pk"]

    def __str__(self) -> str:
        return self.title

    def clean(self) -> None:
        """Refuse a task that belongs to another project.

        Identifiers are tested, as in ``Task.clean()``: ``self.project`` raises
        ``RelatedObjectDoesNotExist`` on a link without a project, a case that
        ``full_clean()`` reports on the ``project`` field itself.
        """
        super().clean()
        if self.task_id is None or self.project_id is None:
            return
        same_project = Task.objects.filter(
            pk=self.task_id, project_id=self.project_id
        ).exists()
        if not same_project:
            raise ValidationError({"task": TASK_OTHER_PROJECT_MESSAGE})


class SupplyStatus(models.TextChoices):
    """Purchase state of a supply; ``RECEIVED`` and ``TAKEN_FROM_STOCK`` are acquired."""

    TO_BUY = "TO_BUY", "À acheter"
    ORDERED = "ORDERED", "Commandé"
    RECEIVED = "RECEIVED", "Reçu"
    TAKEN_FROM_STOCK = "TAKEN_FROM_STOCK", "Pris dans le stock"


class SupplyItem(models.Model):
    """A supply needed by a project, bought or taken from the inventory.

    Create supplies through ``create_supply()``, which fills ``project`` from
    ``task`` and ``name`` from ``inventory_item``: the model fills nothing itself.
    ``inventory_item`` is referenced by a string, so this module does not import
    the inventory models; ``SET_NULL`` keeps the supply if the item is deleted.
    ``quantity > 0`` and unit prices ``NULL`` or ``>= 0`` are checked by the field
    validators and, for writes that skip ``full_clean()``, by ``CHECK`` constraints.
    """

    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="supplies", verbose_name="projet"
    )
    task = models.ForeignKey(
        Task,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="supplies",
        verbose_name="tâche",
    )
    inventory_item = models.ForeignKey(
        "inventory.InventoryItem",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="project_supplies",
        verbose_name="article d'inventaire",
    )
    name = models.CharField("nom", max_length=200)
    quantity = models.DecimalField(
        "quantité",
        max_digits=10,
        decimal_places=2,
        default=Decimal("1.00"),
        validators=[
            MinValueValidator(Decimal("0.01"), message=QUANTITY_NOT_POSITIVE_MESSAGE)
        ],
    )
    unit = models.CharField("unité", max_length=30, blank=True)
    estimated_unit_price = models.DecimalField(
        "prix unitaire estimé",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(Decimal("0.00"), message=UNIT_PRICE_NEGATIVE_MESSAGE)
        ],
    )
    actual_unit_price = models.DecimalField(
        "prix unitaire réel",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(Decimal("0.00"), message=UNIT_PRICE_NEGATIVE_MESSAGE)
        ],
    )
    status = models.CharField(
        "statut", max_length=20, choices=SupplyStatus, default=SupplyStatus.TO_BUY
    )
    supplier_name = models.CharField("fournisseur", max_length=120, blank=True)
    supplier_url = models.URLField("lien du fournisseur", max_length=500, blank=True)
    notes = models.TextField("notes", blank=True)
    created_at = models.DateTimeField("créée le", auto_now_add=True)
    updated_at = models.DateTimeField("modifiée le", auto_now=True)

    class Meta:
        verbose_name = "fourniture"
        verbose_name_plural = "fournitures"
        # Views sort supplies themselves (ticket 017).
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=Decimal("0")),
                name="supplyitem_quantity_positive",
                violation_error_message=QUANTITY_NOT_POSITIVE_MESSAGE,
            ),
            models.CheckConstraint(
                condition=Q(estimated_unit_price__gte=Decimal("0.00"))
                | Q(estimated_unit_price__isnull=True),
                name="supplyitem_estimated_unit_price_not_negative",
                violation_error_message=UNIT_PRICE_NEGATIVE_MESSAGE,
            ),
            models.CheckConstraint(
                condition=Q(actual_unit_price__gte=Decimal("0.00"))
                | Q(actual_unit_price__isnull=True),
                name="supplyitem_actual_unit_price_not_negative",
                violation_error_message=UNIT_PRICE_NEGATIVE_MESSAGE,
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        """Refuse a task that belongs to another project (rule of ``ExternalLink``).

        Identifiers are tested: ``self.project`` raises ``RelatedObjectDoesNotExist``
        on a supply without a project, which ``full_clean()`` reports on the
        ``project`` field itself.
        """
        super().clean()
        if self.task_id is None or self.project_id is None:
            return
        same_project = Task.objects.filter(
            pk=self.task_id, project_id=self.project_id
        ).exists()
        if not same_project:
            raise ValidationError({"task": TASK_OTHER_PROJECT_MESSAGE})
