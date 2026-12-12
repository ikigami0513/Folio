"""Journal models: ``SessionLog``, ``ProjectDecision`` and ``ExternalLink``."""
from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from projects.models import (
    DURATION_NOT_POSITIVE_MESSAGE,
    TASK_OTHER_PROJECT_MESSAGE,
    DecisionStatus,
    ExternalLink,
    LinkType,
    ProjectDecision,
    SessionLog,
    Task,
)
from projects.tests.factories import (
    make_link_type,
    make_project,
    make_task,
    make_user,
)

URL = "https://example.invalid/depot"


class SessionLogTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project()
        self.author = make_user()

    def make_log(self, **overrides: object) -> SessionLog:
        fields: dict[str, object] = {
            "project": self.project,
            "author": self.author,
            "summary": "Séance fictive",
        }
        fields.update(overrides)
        return SessionLog.objects.create(**fields)

    def test_date_default_is_the_function(self) -> None:
        # The field holds the function itself (a patch of the module attribute
        # would not reach it): it is called for each new entry.
        self.assertIs(SessionLog._meta.get_field("date").default, timezone.localdate)
        log = self.make_log()
        log.refresh_from_db()
        self.assertEqual(log.date, timezone.localdate())

    def test_defaults_and_str(self) -> None:
        log = self.make_log(date=date(2026, 3, 4))
        log.refresh_from_db()
        self.assertIsNone(log.duration_minutes)
        self.assertEqual(log.next_step, "")
        self.assertIsNotNone(log.created_at)
        self.assertEqual(str(log), "Serveur fictif — 2026-03-04")

    def test_default_ordering_most_recent_first(self) -> None:
        old = self.make_log(date=date(2026, 1, 1))
        first_today = self.make_log(date=date(2026, 2, 1))
        second_today = self.make_log(date=date(2026, 2, 1))
        self.assertEqual(
            list(SessionLog.objects.all()), [second_today, first_today, old]
        )

    def test_cascade_from_project(self) -> None:
        self.make_log()
        self.project.delete()
        self.assertFalse(SessionLog.objects.exists())

    def test_author_is_protected(self) -> None:
        self.make_log()
        with self.assertRaises(ProtectedError), transaction.atomic():
            self.author.delete()

    def test_zero_duration_refused_by_full_clean(self) -> None:
        log = SessionLog(
            project=self.project, author=self.author, summary="x", duration_minutes=0
        )
        with self.assertRaises(ValidationError) as caught:
            log.full_clean()
        self.assertEqual(
            caught.exception.message_dict["duration_minutes"],
            [DURATION_NOT_POSITIVE_MESSAGE],
        )

    def test_one_minute_and_empty_duration_accepted(self) -> None:
        for duration in (1, None):
            with self.subTest(duration=duration):
                SessionLog(
                    project=self.project,
                    author=self.author,
                    summary="x",
                    duration_minutes=duration,
                ).full_clean()

    def test_zero_duration_refused_by_database(self) -> None:
        log = self.make_log(duration_minutes=30)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SessionLog.objects.filter(pk=log.pk).update(duration_minutes=0)


class ProjectDecisionTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project()
        self.author = make_user()

    def make_decision(self, **overrides: object) -> ProjectDecision:
        fields: dict[str, object] = {
            "project": self.project,
            "author": self.author,
            "title": "Décision fictive",
            "decision": "On garde SQLite.",
        }
        fields.update(overrides)
        return ProjectDecision.objects.create(**fields)

    def test_defaults_str_and_ordering(self) -> None:
        first = self.make_decision()
        second = self.make_decision(title="Autre décision")
        first.refresh_from_db()
        self.assertEqual(first.status, DecisionStatus.ACCEPTED)
        self.assertEqual(first.context, "")
        self.assertEqual(str(first), "Décision fictive")
        self.assertEqual(list(ProjectDecision.objects.all()), [first, second])

    def test_status_labels(self) -> None:
        self.assertEqual(
            [str(label) for label in DecisionStatus.labels],
            ["Proposée", "Acceptée", "Remplacée"],
        )

    def test_cascade_from_project(self) -> None:
        self.make_decision()
        self.project.delete()
        self.assertFalse(ProjectDecision.objects.exists())

    def test_author_is_protected(self) -> None:
        self.make_decision()
        with self.assertRaises(ProtectedError), transaction.atomic():
            self.author.delete()


class ExternalLinkTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project()
        self.other_project = make_project(name="Autre projet", slug="autre-projet")
        self.author = make_user()

    def build_link(self, **overrides: object) -> ExternalLink:
        fields: dict[str, object] = {
            "project": self.project,
            "created_by": self.author,
            "title": "Dépôt fictif",
            "url": URL,
        }
        fields.update(overrides)
        return ExternalLink(**fields)

    def test_defaults_str_and_ordering(self) -> None:
        first = self.build_link()
        first.save()
        second = self.build_link(title="Autre lien")
        second.save()
        first.refresh_from_db()
        self.assertIsNone(first.link_type)
        self.assertIsNone(first.task)
        self.assertEqual(first.notes, "")
        self.assertEqual(str(first), "Dépôt fictif")
        self.assertEqual(list(ExternalLink.objects.all()), [first, second])

    def test_link_type_set(self) -> None:
        link_type = make_link_type()
        link = self.build_link(link_type=link_type)
        link.full_clean()
        link.save()
        link.refresh_from_db()
        self.assertEqual(link.link_type, link_type)
        self.assertEqual(list(link_type.external_links.all()), [link])

    def test_link_type_is_protected(self) -> None:
        link_type = make_link_type()
        self.build_link(link_type=link_type).save()
        with self.assertRaises(ProtectedError), transaction.atomic():
            link_type.delete()

    def test_cascade_from_project(self) -> None:
        self.build_link().save()
        self.project.delete()
        self.assertFalse(ExternalLink.objects.exists())

    def test_created_by_is_protected(self) -> None:
        self.build_link().save()
        with self.assertRaises(ProtectedError), transaction.atomic():
            self.author.delete()

    def test_task_deletion_keeps_link(self) -> None:
        task = make_task(self.project)
        link = self.build_link(task=task)
        link.save()
        task.delete()
        link.refresh_from_db()
        self.assertIsNone(link.task)
        self.assertFalse(Task.objects.exists())

    def test_task_of_project_and_empty_task_accepted(self) -> None:
        self.build_link(task=make_task(self.project)).full_clean()
        self.build_link().full_clean()

    def test_task_of_other_project_refused(self) -> None:
        link = self.build_link(task=make_task(self.other_project))
        with self.assertRaises(ValidationError) as caught:
            link.full_clean()
        self.assertEqual(
            caught.exception.message_dict["task"], [TASK_OTHER_PROJECT_MESSAGE]
        )

    def test_link_without_project_does_not_crash(self) -> None:
        link = self.build_link(project=None, task=make_task(self.project))
        with self.assertRaises(ValidationError) as caught:
            link.full_clean()
        self.assertIn("project", caught.exception.message_dict)
        self.assertNotIn("task", caught.exception.message_dict)


class LinkTypeTests(TestCase):
    def test_defaults_str_and_ordering(self) -> None:
        tutorial = make_link_type("Tutoriel")
        doc = make_link_type("Documentation")
        tutorial.refresh_from_db()
        self.assertTrue(tutorial.is_active)
        self.assertEqual(str(tutorial), "Tutoriel")
        self.assertEqual(list(LinkType.objects.all()), [doc, tutorial])

    def test_name_unique(self) -> None:
        make_link_type("Fournisseur")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LinkType.objects.create(name="Fournisseur")

    def test_unused_type_can_be_deleted(self) -> None:
        link_type = make_link_type()
        link_type.delete()
        self.assertFalse(LinkType.objects.exists())
