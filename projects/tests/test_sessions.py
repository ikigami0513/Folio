"""``log_session()``: journal entry and copy of the next step to the project."""
from datetime import date

from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase

from projects.models import Project, SessionLog
from projects.services.sessions import log_session
from projects.tests.factories import make_project, make_user


class LogSessionTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project(next_action="Ancienne action")
        self.author = make_user()

    def test_creates_log_with_extra_fields(self) -> None:
        log = log_session(
            project=self.project,
            author=self.author,
            summary="Installation du serveur",
            date=date(2026, 3, 4),
            duration_minutes=90,
        )
        log.refresh_from_db()
        self.assertEqual(log.project, self.project)
        self.assertEqual(log.author, self.author)
        self.assertEqual(log.summary, "Installation du serveur")
        self.assertEqual(log.date, date(2026, 3, 4))
        self.assertEqual(log.duration_minutes, 90)

    def test_next_step_updates_project_in_db_and_instance(self) -> None:
        log_session(
            project=self.project,
            author=self.author,
            summary="Séance",
            next_step="Configurer les sauvegardes",
        )
        self.assertEqual(self.project.next_action, "Configurer les sauvegardes")
        self.assertEqual(
            Project.objects.get(pk=self.project.pk).next_action,
            "Configurer les sauvegardes",
        )

    def test_empty_next_step_leaves_project_unchanged(self) -> None:
        before = Project.objects.get(pk=self.project.pk).updated_at
        log_session(project=self.project, author=self.author, summary="Séance")
        stored = Project.objects.get(pk=self.project.pk)
        self.assertEqual(stored.next_action, "Ancienne action")
        self.assertEqual(stored.updated_at, before)
        self.assertEqual(self.project.next_action, "Ancienne action")

    def test_stale_instance_does_not_overwrite_other_fields(self) -> None:
        Project.objects.filter(pk=self.project.pk).update(
            name="Nom changé ailleurs", description="Description changée ailleurs"
        )
        log_session(
            project=self.project,
            author=self.author,
            summary="Séance",
            next_step="Étape suivante",
        )
        stored = Project.objects.get(pk=self.project.pk)
        self.assertEqual(stored.name, "Nom changé ailleurs")
        self.assertEqual(stored.description, "Description changée ailleurs")
        self.assertEqual(stored.next_action, "Étape suivante")

    def test_invalid_log_writes_nothing(self) -> None:
        with self.assertRaises(ValidationError) as caught, transaction.atomic():
            log_session(
                project=self.project,
                author=self.author,
                summary="",
                next_step="Ne doit pas être recopiée",
            )
        self.assertIn("summary", caught.exception.message_dict)
        self.assertFalse(SessionLog.objects.exists())
        self.assertEqual(
            Project.objects.get(pk=self.project.pk).next_action, "Ancienne action"
        )

    def test_zero_duration_writes_nothing(self) -> None:
        with self.assertRaises(ValidationError), transaction.atomic():
            log_session(
                project=self.project,
                author=self.author,
                summary="Séance",
                next_step="Ne doit pas être recopiée",
                duration_minutes=0,
            )
        self.assertFalse(SessionLog.objects.exists())
        self.assertEqual(
            Project.objects.get(pk=self.project.pk).next_action, "Ancienne action"
        )
