"""``Task``: defaults, labels, deletion rules, ``completed_at`` and assignee check."""
from datetime import UTC, datetime
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document
from projects.models import (
    ASSIGNEE_NOT_MEMBER_MESSAGE,
    DurationBucket,
    EnergyLevel,
    ProjectRole,
    Task,
    TaskPriority,
    TaskStatus,
)
from projects.tests.factories import make_membership, make_project, make_task, make_user

FIRST_INSTANT = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
SECOND_INSTANT = datetime(2026, 3, 5, 18, 0, tzinfo=UTC)


def frozen_clock(instant: datetime) -> mock._patch:
    """Patch ``django.utils.timezone.now``, read by ``Task.save()`` at call time."""
    return mock.patch("django.utils.timezone.now", return_value=instant)


class TaskModelTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project()

    def test_defaults(self) -> None:
        task = make_task(self.project)
        task.refresh_from_db()
        self.assertEqual(str(task), "Tâche fictive")
        self.assertEqual(task.status, TaskStatus.TODO)
        self.assertEqual(task.priority, TaskPriority.MEDIUM)
        self.assertEqual(task.duration_bucket, DurationBucket.MIN_30)
        self.assertEqual(task.duration_bucket, "30M")
        self.assertEqual(task.energy_level, EnergyLevel.MEDIUM)
        self.assertIsNone(task.assignee)
        self.assertEqual(task.description, "")
        self.assertEqual(task.waiting_reason, "")
        self.assertIsNone(task.due_date)
        self.assertIsNone(task.completed_at)
        self.assertIsNotNone(task.created_at)
        self.assertIsNotNone(task.updated_at)

    def test_ordering_by_pk(self) -> None:
        first = make_task(self.project, title="Zinc")
        second = make_task(self.project, title="Abri")
        self.assertEqual(list(Task.objects.all()), [first, second])

    def test_deleting_project_deletes_tasks(self) -> None:
        make_task(self.project)
        self.project.delete()
        self.assertFalse(Task.objects.exists())

    def test_deleting_assignee_clears_assignee(self) -> None:
        # Not a member: a membership would PROTECT the user. Inserted without
        # full_clean(), which would refuse this assignee.
        outsider = make_user("bob")
        task = make_task(self.project, assignee=outsider)
        self.assertEqual(list(outsider.assigned_tasks.all()), [task])
        outsider.delete()
        task.refresh_from_db()
        self.assertIsNone(task.assignee)

    def test_relations(self) -> None:
        self.assertEqual(Task._meta.get_field("project").remote_field.related_name, "tasks")
        documents = Task._meta.get_field("documents")
        self.assertEqual(documents.related_model._meta.label, "documents.Document")
        self.assertTrue(documents.blank)
        self.assertEqual(documents.remote_field.related_name, "tasks")


class TaskDocumentsTests(TemporaryMediaTestCase):
    def test_documents_attachable(self) -> None:
        task = make_task(make_project())
        document = make_document()
        task.documents.add(document)
        self.assertEqual(list(task.documents.all()), [document])
        self.assertEqual(list(document.tasks.all()), [task])


class CompletedAtTests(TestCase):
    def setUp(self) -> None:
        self.task = make_task(make_project())

    def test_set_when_done(self) -> None:
        self.task.status = TaskStatus.DONE
        with frozen_clock(FIRST_INSTANT):
            self.task.save()
        self.task.refresh_from_db()
        self.assertEqual(self.task.completed_at, FIRST_INSTANT)

    def test_kept_while_done(self) -> None:
        self.task.status = TaskStatus.DONE
        with frozen_clock(FIRST_INSTANT):
            self.task.save()
        self.task.title = "Titre corrigé"
        with frozen_clock(SECOND_INSTANT):
            self.task.save()
        self.task.refresh_from_db()
        self.assertEqual(self.task.completed_at, FIRST_INSTANT)

    def test_cleared_when_reopened(self) -> None:
        self.task.status = TaskStatus.DONE
        with frozen_clock(FIRST_INSTANT):
            self.task.save()
        self.task.status = TaskStatus.IN_PROGRESS
        self.task.save()
        self.task.refresh_from_db()
        self.assertIsNone(self.task.completed_at)

    def test_set_again_after_reopening(self) -> None:
        self.task.status = TaskStatus.DONE
        with frozen_clock(FIRST_INSTANT):
            self.task.save()
        self.task.status = TaskStatus.WAITING
        self.task.save()
        self.task.status = TaskStatus.DONE
        with frozen_clock(SECOND_INSTANT):
            self.task.save()
        self.task.refresh_from_db()
        self.assertEqual(self.task.completed_at, SECOND_INSTANT)

    def test_set_on_direct_creation_as_done(self) -> None:
        with frozen_clock(FIRST_INSTANT):
            task = make_task(self.task.project, status=TaskStatus.DONE)
        task.refresh_from_db()
        self.assertEqual(task.completed_at, FIRST_INSTANT)

    def test_stale_value_cleared_on_non_done_task(self) -> None:
        task = make_task(self.task.project, completed_at=FIRST_INSTANT)
        task.refresh_from_db()
        self.assertIsNone(task.completed_at)


class AssigneeValidationTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project()
        self.user = make_user()

    def task(self, **fields: object) -> Task:
        return Task(project=self.project, title="Tâche fictive", **fields)

    def test_non_member_refused_under_assignee(self) -> None:
        with self.assertRaises(ValidationError) as context:
            self.task(assignee=self.user).full_clean()
        self.assertEqual(
            context.exception.message_dict, {"assignee": [ASSIGNEE_NOT_MEMBER_MESSAGE]}
        )

    def test_member_accepted_for_each_role(self) -> None:
        for index, role in enumerate(ProjectRole):
            with self.subTest(role=role):
                user = make_user(f"membre{index}")
                make_membership(self.project, user, role)
                self.task(assignee=user).full_clean()

    def test_empty_assignee_accepted(self) -> None:
        self.task().full_clean()

    def test_member_of_another_project_refused(self) -> None:
        other = make_project(name="Autre", slug="autre")
        make_membership(other, self.user, ProjectRole.OWNER)
        with self.assertRaises(ValidationError) as context:
            self.task(assignee=self.user).full_clean()
        self.assertIn("assignee", context.exception.message_dict)

    def test_task_without_project_does_not_crash(self) -> None:
        task = Task(title="Tâche fictive", assignee=self.user)
        with self.assertRaises(ValidationError) as context:
            task.full_clean()
        self.assertIn("project", context.exception.message_dict)
        self.assertNotIn("assignee", context.exception.message_dict)


class TaskLabelTests(SimpleTestCase):
    def test_choices_in_french(self) -> None:
        self.assertEqual(
            TaskStatus.labels, ["À faire", "En cours", "En attente", "Terminée"]
        )
        self.assertEqual(TaskPriority.labels, ["Basse", "Moyenne", "Haute"])
        self.assertEqual(EnergyLevel.labels, ["Faible", "Moyenne", "Élevée"])
        self.assertEqual(
            DurationBucket.labels,
            ["15 minutes", "30 minutes", "1 heure", "2 heures ou plus"],
        )

    def test_duration_values(self) -> None:
        self.assertEqual(DurationBucket.values, ["15M", "30M", "1H", "2H_PLUS"])

    def test_verbose_names(self) -> None:
        self.assertEqual(Task._meta.verbose_name, "tâche")
        self.assertEqual(Task._meta.verbose_name_plural, "tâches")
        self.assertEqual(Task._meta.get_field("assignee").verbose_name, "responsable")
