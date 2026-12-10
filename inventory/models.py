"""Catalog of the household equipment, spread over several inventories.

``inventory`` imports neither ``budget`` nor ``projects``
(docs/ARCHITECTURE_MASTER.md section 3).
"""
import uuid
from decimal import Decimal
from pathlib import PurePath

from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, validate_slug
from django.db import models
from django.db.models import Q

from inventory.services.locations import normalize_bin_code

# No "svg": an SVG may embed JavaScript that would run with the admin session.
PHOTO_EXTENSIONS = ["jpg", "jpeg", "png", "webp"]

QUANTITY_NEGATIVE_MESSAGE = "La quantité ne peut pas être négative."
MIN_STOCK_ALERT_NEGATIVE_MESSAGE = "Le seuil d'alerte ne peut pas être négatif."


def item_photo_path(instance: "InventoryItem", filename: str) -> str:
    """Return the storage path of a new photo, relative to ``MEDIA_ROOT``.

    ``inventory/<inventory slug>/<uuid8><ext>``: the original name is dropped (it
    may hold personal data) and the extension is lowercased. The path is fixed at
    upload: moving the item or renaming the slug later does not move the file.

    Migrations reference this function by its import path: never rename or move it.
    """
    slug = instance.inventory.slug
    # objects.create() skips field validators: an unchecked slug must never
    # become a directory name.
    validate_slug(slug)
    extension = PurePath(filename).suffix.lower()
    return f"inventory/{slug}/{uuid.uuid4().hex[:8]}{extension}"


class Inventory(models.Model):
    """A place holding stock (workshop, cellar, office...)."""

    name = models.CharField("nom", max_length=100, unique=True)
    slug = models.SlugField("identifiant", max_length=110, unique=True)
    description = models.TextField("description", blank=True)
    is_active = models.BooleanField("actif", default=True)
    created_at = models.DateTimeField("créé le", auto_now_add=True)

    class Meta:
        verbose_name = "inventaire"
        verbose_name_plural = "inventaires"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ItemCategory(models.Model):
    """Kind of item (hardware, electronics, tools...), shared by all inventories."""

    name = models.CharField("nom", max_length=80, unique=True)
    slug = models.SlugField("identifiant", max_length=90, unique=True)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        verbose_name = "catégorie d'articles"
        verbose_name_plural = "catégories d'articles"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ItemCondition(models.TextChoices):
    """Physical state of an item, as household stock is partly salvaged."""

    NEW = "NEW", "Neuf"
    SALVAGED = "SALVAGED", "Récupération"
    USED = "USED", "Occasion"
    TO_TEST = "TO_TEST", "À tester"


class InventoryItem(models.Model):
    """An item reference stored in one bin of one inventory.

    ``inventory`` and ``category`` are ``PROTECT``: removing a room or a category
    must never erase the stock it holds.
    """

    inventory = models.ForeignKey(
        Inventory, on_delete=models.PROTECT, related_name="items", verbose_name="inventaire"
    )
    name = models.CharField("nom", max_length=200)
    reference = models.CharField("référence", max_length=120, blank=True, db_index=True)
    category = models.ForeignKey(
        ItemCategory, on_delete=models.PROTECT, related_name="items", verbose_name="catégorie"
    )
    bin_code = models.CharField(
        "code de bac", max_length=30, db_index=True, help_text="Exemple : A-4-2."
    )
    quantity = models.DecimalField(
        "quantité", max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    unit = models.CharField("unité", max_length=30, default="pièce")
    min_stock_alert = models.DecimalField(
        "seuil d'alerte",
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Alerte quand la quantité atteint ce seuil ; 0 = jamais d'alerte.",
    )
    condition = models.CharField(
        "état", max_length=15, choices=ItemCondition, default=ItemCondition.NEW
    )
    specs = models.TextField("caractéristiques", blank=True)
    datasheet_url = models.URLField("lien de la fiche technique", max_length=500, blank=True)
    photo = models.ImageField(
        "photo",
        upload_to=item_photo_path,
        null=True,
        blank=True,
        validators=[FileExtensionValidator(allowed_extensions=PHOTO_EXTENSIONS)],
    )
    documents = models.ManyToManyField(
        "documents.Document",
        blank=True,
        related_name="inventory_items",
        verbose_name="documents",
    )
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("modifié le", auto_now=True)

    class Meta:
        verbose_name = "article"
        verbose_name_plural = "articles"
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=Decimal("0.00")),
                name="inventoryitem_quantity_not_negative",
                violation_error_message=QUANTITY_NEGATIVE_MESSAGE,
            ),
            models.CheckConstraint(
                condition=Q(min_stock_alert__gte=Decimal("0.00")),
                name="inventoryitem_min_stock_alert_not_negative",
                violation_error_message=MIN_STOCK_ALERT_NEGATIVE_MESSAGE,
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        """Normalize the bin code, reporting a bad one under its own form field."""
        super().clean()
        try:
            self.bin_code = normalize_bin_code(self.bin_code)
        except ValidationError as error:
            raise ValidationError({"bin_code": error}) from error

    def save(self, *args: object, **kwargs: object) -> None:
        """Normalize here too: ``objects.create()`` never calls ``clean()``."""
        self.bin_code = normalize_bin_code(self.bin_code)
        super().save(*args, **kwargs)

    @property
    def is_low_stock(self) -> bool:
        """Whether to restock; a zero threshold means the item is not watched."""
        return self.min_stock_alert > 0 and self.quantity <= self.min_stock_alert

    @property
    def full_location(self) -> str:
        """Where to find the item, e.g. ``Atelier / A-4-2``."""
        return f"{self.inventory.name} / {self.bin_code}"

    @property
    def cabinet_code(self) -> str:
        """First segment of the bin code: the piece of furniture."""
        return self.bin_code.split("-", 1)[0]
