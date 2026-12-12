"""Models of the projects core: defaults, labels, constraints, deletion rules."""
import re
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import SimpleTestCase, TestCase

from projects.models import (
    BUDGET_LIMIT_NEGATIVE_MESSAGE,
    Project,
    ProjectCategory,
    ProjectMembership,
    ProjectRole,
    ProjectStatus,
)
from projects.tests.factories import make_category, make_membership, make_project, make_user


class ProjectModelTests(TestCase):
    def test_str_is_name(self) -> None:
        self.assertEqual(str(make_category("Électronique")), "Électronique")
        self.assertEqual(str(make_project(name="Atelier fictif")), "Atelier fictif")

    def test_defaults(self) -> None:
        project = make_project()
        membership = make_membership(project, make_user())
        project.refresh_from_db()
        membership.refresh_from_db()
        self.assertTrue(project.category.is_active)
        self.assertEqual(project.status, ProjectStatus.ACTIVE)
        self.assertEqual(project.description, "")
        self.assertEqual(project.next_action, "")
        self.assertIsNone(project.budget_limit)
        self.assertIsNone(project.target_date)
        self.assertIsNotNone(project.created_at)
        self.assertIsNotNone(project.updated_at)
        self.assertEqual(membership.role, ProjectRole.EDITOR)
        self.assertIsNotNone(membership.joined_at)

    def test_budget_limit_keeps_cents(self) -> None:
        project = make_project(budget_limit=Decimal("1234.50"))
        project.refresh_from_db()
        self.assertEqual(str(project.budget_limit), "1234.50")

    def test_ordering_by_name(self) -> None:
        make_category("Travaux")
        make_category("Bricolage")
        self.assertEqual(
            [category.name for category in ProjectCategory.objects.all()],
            ["Bricolage", "Travaux"],
        )
        make_project(name="Zinc", slug="zinc")
        make_project(name="Abri", slug="abri")
        self.assertEqual(
            [project.name for project in Project.objects.all()], ["Abri", "Zinc"]
        )

    def test_category_name_unique(self) -> None:
        make_category("Dev")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProjectCategory.objects.create(name="Dev")

    def test_project_slug_unique(self) -> None:
        make_project(slug="doublon")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_project(name="Autre", slug="doublon")

    def test_documents_relation(self) -> None:
        field = Project._meta.get_field("documents")
        self.assertEqual(field.related_model._meta.label, "documents.Document")
        self.assertTrue(field.blank)
        self.assertEqual(field.remote_field.related_name, "projects")


class MembershipConstraintTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project()
        self.user = make_user()
        make_membership(self.project, self.user)

    def test_same_user_twice_refused_in_database(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProjectMembership.objects.create(
                project=self.project, user=self.user, role=ProjectRole.VIEWER
            )

    def test_same_user_twice_refused_by_full_clean(self) -> None:
        duplicate = ProjectMembership(project=self.project, user=self.user)
        with self.assertRaises(ValidationError) as context:
            duplicate.full_clean()
        self.assertIn(
            "Cet utilisateur est déjà membre de ce projet.", context.exception.messages
        )

    def test_same_user_in_another_project_accepted(self) -> None:
        other = make_project(name="Autre", slug="autre")
        make_membership(other, self.user)
        self.assertEqual(self.user.project_memberships.count(), 2)

    def test_unknown_role_refused_by_full_clean(self) -> None:
        membership = ProjectMembership(
            project=self.project, user=make_user("bob"), role="ADMIN"
        )
        with self.assertRaises(ValidationError) as context:
            membership.full_clean()
        self.assertIn("role", context.exception.message_dict)


class DeletionTests(TestCase):
    def test_deleting_project_deletes_memberships(self) -> None:
        project = make_project()
        make_membership(project, make_user(), ProjectRole.OWNER)
        make_membership(project, make_user("bob"))
        project.delete()
        self.assertFalse(ProjectMembership.objects.exists())

    def test_deleting_used_category_refused(self) -> None:
        project = make_project()
        with self.assertRaises(ProtectedError), transaction.atomic():
            project.category.delete()
        self.assertTrue(Project.objects.filter(pk=project.pk).exists())

    def test_deleting_unused_category_accepted(self) -> None:
        make_category("Vide").delete()
        self.assertFalse(ProjectCategory.objects.filter(name="Vide").exists())

    def test_deleting_member_user_refused(self) -> None:
        project = make_project()
        user = make_user()
        make_membership(project, user, ProjectRole.OWNER)
        with self.assertRaises(ProtectedError), transaction.atomic():
            user.delete()
        self.assertTrue(ProjectMembership.objects.filter(user=user).exists())

    def test_deleting_user_without_membership_accepted(self) -> None:
        user = make_user("bob")
        user.delete()
        self.assertFalse(type(user).objects.filter(username="bob").exists())


class BudgetLimitTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project()

    def test_negative_refused_by_full_clean(self) -> None:
        self.project.budget_limit = Decimal("-0.01")
        with self.assertRaises(ValidationError) as context:
            self.project.full_clean()
        self.assertIn(
            BUDGET_LIMIT_NEGATIVE_MESSAGE, context.exception.message_dict["budget_limit"]
        )

    def test_negative_refused_in_database(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            Project.objects.filter(pk=self.project.pk).update(budget_limit=Decimal("-0.01"))
        self.project.refresh_from_db()
        self.assertIsNone(self.project.budget_limit)

    def test_zero_and_null_accepted(self) -> None:
        for value in (Decimal("0.00"), None):
            with self.subTest(value=value):
                self.project.budget_limit = value
                self.project.full_clean()
                self.project.save()
                self.project.refresh_from_db()
                self.assertEqual(self.project.budget_limit, value)


class LabelTests(SimpleTestCase):
    def test_choices_in_french(self) -> None:
        self.assertEqual(
            ProjectStatus.labels, ["Idée", "En cours", "En pause", "Terminé", "Archivé"]
        )
        self.assertEqual(ProjectRole.labels, ["Propriétaire", "Éditeur", "Lecteur"])

    def test_app_verbose_name(self) -> None:
        from django.apps import apps

        self.assertEqual(apps.get_app_config("projects").verbose_name, "Projets & Chantiers")


class DependencyGraphTests(SimpleTestCase):
    """``projects`` never imports ``budget`` (same level as ``inventory``).

    ``inventory`` is allowed since ticket 014: ``projects`` sits above it in the
    graph and calls its ``services/``. Only real import statements count (start
    of a line), so a docstring such as "see the budget app" does not trip the
    guard.
    """

    FORBIDDEN_IMPORT = re.compile(r"^\s*(from|import)\s+budget\b", re.MULTILINE)

    def test_no_forbidden_import(self) -> None:
        app_dir = Path(settings.BASE_DIR) / "projects"
        for path in app_dir.rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            with self.subTest(path=str(path)):
                self.assertIsNone(self.FORBIDDEN_IMPORT.search(source))

    def test_pattern_ignores_mentions_but_catches_imports(self) -> None:
        mention = '"""Name copied from inventory_item.name, see the budget app."""\n'
        self.assertIsNone(self.FORBIDDEN_IMPORT.search(mention))
        for statement in (
            "from budget.models import Transaction",
            "    import budget",
            "from budget.services.balances import current_balance",
        ):
            with self.subTest(statement=statement):
                self.assertIsNotNone(self.FORBIDDEN_IMPORT.search(mention + statement))
        for allowed in (
            "import budget_tools\n",
            "from inventory.services.stock import adjust_stock\n",
            "import inventory\n",
        ):
            with self.subTest(allowed=allowed):
                self.assertIsNone(self.FORBIDDEN_IMPORT.search(allowed))
