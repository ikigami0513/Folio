"""Admin of the objects attached to a project: rights follow the parent project.

Tasks, work sessions, decisions, external links and supplies
(docs/ARCHITECTURE_MASTER.md sections 8.2 and 8.3): Django permission of the
model AND role on the project. The supplies' own behaviour is tested in
``test_admin_supplies.py``.
"""
from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser
from django.contrib.messages import get_messages
from django.db import connection
from django.db.models import Model
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from projects.models import (
    ASSIGNEE_NOT_MEMBER_MESSAGE,
    TASK_OTHER_PROJECT_MESSAGE,
    ExternalLink,
    Project,
    ProjectDecision,
    ProjectRole,
    SessionLog,
    Task,
    TaskStatus,
)
from projects.tests.factories import make_membership, make_project, make_supply, make_task
from projects.tests.test_admin import staff

User = get_user_model()

CHILD_MODELS = ("task", "sessionlog", "projectdecision", "externallink", "supplyitem")
CHILD_PERMS = tuple(
    f"{action}_{model}"
    for model in CHILD_MODELS
    for action in ("view", "add", "change", "delete")
)
ALL_PERMS = ("view_project", "change_project", *CHILD_PERMS)


def changelist_url(model_name: str) -> str:
    return reverse(f"admin:projects_{model_name}_changelist")


def add_url(model_name: str) -> str:
    return reverse(f"admin:projects_{model_name}_add")


def change_url(obj: Model) -> str:
    return reverse(f"admin:projects_{obj._meta.model_name}_change", args=[obj.pk])


def delete_url(obj: Model) -> str:
    return reverse(f"admin:projects_{obj._meta.model_name}_delete", args=[obj.pk])


def make_children(project: Project, author: AbstractUser, label: str) -> dict[str, Model]:
    """One object of each attached model in the project, named after ``label``."""
    task = make_task(project, title=f"Tâche {label}")
    return {
        "task": task,
        "sessionlog": SessionLog.objects.create(
            project=project, author=author, summary=f"Séance {label}"
        ),
        "projectdecision": ProjectDecision.objects.create(
            project=project, author=author, title=f"Décision {label}", decision="Oui"
        ),
        "externallink": ExternalLink.objects.create(
            project=project,
            created_by=author,
            title=f"Lien {label}",
            url="https://exemple.invalid/",
        ),
        "supplyitem": make_supply(project, name=f"Fourniture {label}"),
    }


class ChildAdminMixin:
    """Project A (alice OWNER, bob EDITOR, carol VIEWER), project B (dave OWNER).

    Holds no ``test_*`` method, so nothing runs twice.
    """

    def setUp(self) -> None:
        super().setUp()
        self.alice = staff("alice", *ALL_PERMS)
        self.bob = staff("bob", *ALL_PERMS)
        self.carol = staff("carol", *ALL_PERMS)
        self.dave = staff("dave", *ALL_PERMS)
        self.project = make_project(name="Rack fictif", slug="rack-fictif")
        self.other = make_project(name="Atelier secret", slug="atelier-secret")
        make_membership(self.project, self.alice, ProjectRole.OWNER)
        make_membership(self.project, self.bob, ProjectRole.EDITOR)
        make_membership(self.project, self.carol, ProjectRole.VIEWER)
        make_membership(self.other, self.dave, ProjectRole.OWNER)
        self.mine = make_children(self.project, self.alice, "du rack")
        self.secret = make_children(self.other, self.dave, "confidentielle")

    def listed(self, model_name: str, **params: str) -> list[Model]:
        response = self.client.get(changelist_url(model_name), params)
        self.assertEqual(response.status_code, 200)
        return list(response.context["cl"].result_list)

    def messages_of(self, response, level_tag: str) -> list[str]:
        return [
            str(message)
            for message in get_messages(response.wsgi_request)
            if message.level_tag == level_tag
        ]


class ChildListTests(ChildAdminMixin, TestCase):
    def test_members_see_the_objects_of_their_projects_only(self) -> None:
        for model_name in CHILD_MODELS:
            for user in [self.alice, self.bob, self.carol]:
                with self.subTest(model=model_name, user=user.username):
                    self.client.force_login(user)
                    self.assertEqual(self.listed(model_name), [self.mine[model_name]])
            with self.subTest(model=model_name, user="dave"):
                self.client.force_login(self.dave)
                self.assertEqual(self.listed(model_name), [self.secret[model_name]])

    def test_non_member_with_view_permissions_sees_nothing(self) -> None:
        self.client.force_login(staff("eve", *CHILD_PERMS))
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                self.assertEqual(self.listed(model_name), [])

    def test_superuser_sees_everything(self) -> None:
        self.client.force_login(
            User.objects.create_superuser(username="admin", password="mot-de-passe-fictif")
        )
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                self.assertCountEqual(
                    self.listed(model_name), [self.mine[model_name], self.secret[model_name]]
                )

    def test_project_filter_names_accessible_projects_only(self) -> None:
        self.client.force_login(self.alice)
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                response = self.client.get(changelist_url(model_name))
                self.assertContains(response, "Rack fictif")
                self.assertNotContains(response, "Atelier secret")
                self.assertNotContains(response, "Tâche confidentielle")
                self.assertEqual(
                    self.listed(model_name, project__id__exact=str(self.project.pk)),
                    [self.mine[model_name]],
                )

    def test_non_member_object_redirects_without_its_name(self) -> None:
        self.client.force_login(self.alice)
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                obj = self.secret[model_name]
                self.assertRedirects(self.client.get(change_url(obj)), reverse("admin:index"))
                followed = self.client.get(change_url(obj), follow=True)
                self.assertNotContains(followed, "Atelier secret")

    def test_query_count_is_constant(self) -> None:
        self.client.force_login(self.alice)
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                self.client.get(changelist_url(model_name))  # fills the one-off caches
                with CaptureQueriesContext(connection) as one_object:
                    self.client.get(changelist_url(model_name))
                # Read now: the capture slices the live query log.
                expected = len(one_object)
                self.assertEqual(len(self.listed(model_name)), 1)
                for number in range(2):
                    project = make_project(
                        name=f"Projet {model_name} {number}", slug=f"projet-{model_name}-{number}"
                    )
                    make_membership(project, self.alice, ProjectRole.OWNER)
                    make_children(project, self.alice, f"{model_name} {number}")
                self.assertEqual(len(self.listed(model_name)), 3)
                with self.assertNumQueries(expected):
                    self.client.get(changelist_url(model_name))
                Project.objects.exclude(pk__in=[self.project.pk, self.other.pk]).delete()


class ChildAccessTests(ChildAdminMixin, TestCase):
    def test_viewer_reads_only(self) -> None:
        self.client.force_login(self.carol)
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                obj = self.mine[model_name]
                response = self.client.get(change_url(obj))
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.context["has_change_permission"])
                self.assertEqual(self.client.post(change_url(obj), {}).status_code, 403)
                self.assertEqual(self.client.get(delete_url(obj)).status_code, 403)
                self.assertEqual(
                    self.client.post(delete_url(obj), {"post": "yes"}).status_code, 403
                )
                self.assertTrue(type(obj).objects.filter(pk=obj.pk).exists())

    def test_editor_deletes(self) -> None:
        self.client.force_login(self.bob)
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                obj = self.mine[model_name]
                response = self.client.post(delete_url(obj), {"post": "yes"})
                self.assertRedirects(response, changelist_url(model_name))
                self.assertFalse(type(obj).objects.filter(pk=obj.pk).exists())

    def test_editor_deletes_by_bulk_action(self) -> None:
        self.client.force_login(self.bob)
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                obj = self.mine[model_name]
                self.client.post(
                    changelist_url(model_name),
                    {"action": "delete_selected", "_selected_action": [str(obj.pk)], "post": "yes"},
                )
                self.assertFalse(type(obj).objects.filter(pk=obj.pk).exists())

    def test_bulk_deletion_refused_if_one_object_is_not_editable(self) -> None:
        # carol reads project A only, but edits her own project C.
        own = make_project(name="Projet de Carol", slug="projet-de-carol")
        make_membership(own, self.carol, ProjectRole.EDITOR)
        hers = make_children(own, self.carol, "de Carol")
        self.client.force_login(self.carol)
        for model_name in CHILD_MODELS:
            for extra in [{}, {"post": "yes"}]:
                with self.subTest(model=model_name, confirmed=bool(extra)):
                    selected = [self.mine[model_name], hers[model_name]]
                    response = self.client.post(
                        changelist_url(model_name),
                        {
                            "action": "delete_selected",
                            "_selected_action": [str(obj.pk) for obj in selected],
                            **extra,
                        },
                    )
                    self.assertEqual(response.status_code, 403)
                    model = type(selected[0])
                    self.assertEqual(
                        model.objects.filter(pk__in=[obj.pk for obj in selected]).count(), 2
                    )

    def test_project_choices_limited_to_editable_projects(self) -> None:
        cases = [(self.alice, [self.project]), (self.bob, [self.project]), (self.carol, [])]
        for model_name in CHILD_MODELS:
            for user, expected in cases:
                with self.subTest(model=model_name, user=user.username):
                    self.client.force_login(user)
                    response = self.client.get(add_url(model_name))
                    self.assertEqual(response.status_code, 200)
                    form = response.context["adminform"].form
                    self.assertEqual(list(form.fields["project"].queryset), expected)
                    self.assertNotContains(response, "Atelier secret")

    def test_viewer_cannot_add_to_a_project_it_reads(self) -> None:
        self.client.force_login(self.carol)
        response = self.client.post(
            add_url("projectdecision"),
            {
                "project": str(self.project.pk),
                "title": "Intrusion",
                "status": "ACCEPTED",
                "decision": "Non",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["adminform"].form.has_error("project"))
        self.assertFalse(ProjectDecision.objects.filter(title="Intrusion").exists())


class FrozenProjectTests(ChildAdminMixin, TestCase):
    """``project`` is read-only on every change page: an object never moves."""

    def change_data(self, model_name: str, target: Project) -> dict[str, str]:
        """Valid change form of the object of project A, posting ``target`` as project."""
        data = {
            "task": {
                "title": "Tâche renommée",
                "description": "",
                "status": TaskStatus.TODO,
                "priority": "MEDIUM",
                "duration_bucket": "30M",
                "energy_level": "MEDIUM",
                "assignee": "",
                "waiting_reason": "",
                "due_date": "",
            },
            "sessionlog": {
                "date": "2026-12-13",
                "duration_minutes": "",
                "summary": "Séance renommée",
                "next_step": "",
            },
            "projectdecision": {
                "title": "Décision renommée",
                "status": "ACCEPTED",
                "context": "",
                "decision": "Oui",
            },
            "externallink": {
                "task": "",
                "title": "Lien renommé",
                "url": "https://exemple.invalid/",
                "link_type": "",
                "notes": "",
            },
            "supplyitem": {
                "task": "",
                "inventory_item": "",
                "name": "Fourniture renommée",
                "quantity": "2.00",
                "unit": "",
                "estimated_unit_price": "",
                "actual_unit_price": "",
                "status": "TO_BUY",
                "supplier_name": "",
                "supplier_url": "",
                "notes": "",
            },
        }[model_name]
        return {"project": str(target.pk), **data}

    def test_project_read_only_on_change_pages(self) -> None:
        self.client.force_login(self.bob)
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                response = self.client.get(change_url(self.mine[model_name]))
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("project", response.context["adminform"].form.fields)
                self.assertContains(response, "Rack fictif")

    def test_project_still_chosen_on_add_pages(self) -> None:
        self.client.force_login(self.bob)
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                response = self.client.get(add_url(model_name))
                self.assertIn("project", response.context["adminform"].form.fields)

    def test_posted_project_moves_nothing(self) -> None:
        # bob edits a second project: moving there would be allowed by the choices.
        second = make_project(name="Second projet", slug="second-projet")
        make_membership(second, self.bob, ProjectRole.EDITOR)
        self.client.force_login(self.bob)
        for model_name in CHILD_MODELS:
            with self.subTest(model=model_name):
                obj = self.mine[model_name]
                response = self.client.post(change_url(obj), self.change_data(model_name, second))
                self.assertRedirects(response, changelist_url(model_name))
                obj.refresh_from_db()
                self.assertEqual(obj.project, self.project)
                # The rest of the form was saved: only the project was ignored.
                self.assertIn("renommé", getattr(obj, self.RENAMED_FIELD[model_name]))

    RENAMED_FIELD = {
        "task": "title",
        "sessionlog": "summary",
        "projectdecision": "title",
        "externallink": "title",
        "supplyitem": "name",
    }


class TaskAdminTests(ChildAdminMixin, TestCase):
    def task_data(self, **overrides: str) -> dict[str, str]:
        data = {
            "project": str(self.project.pk),
            "title": "Poser les étagères",
            "description": "",
            "status": TaskStatus.TODO,
            "priority": "MEDIUM",
            "duration_bucket": "30M",
            "energy_level": "MEDIUM",
            "assignee": "",
            "waiting_reason": "",
            "due_date": "",
        }
        data.update(overrides)
        return data

    def test_editor_adds_and_changes_a_task(self) -> None:
        self.client.force_login(self.bob)
        response = self.client.post(add_url("task"), self.task_data(assignee=str(self.carol.pk)))
        self.assertRedirects(response, changelist_url("task"))
        task = Task.objects.get(title="Poser les étagères")
        self.assertEqual(task.assignee, self.carol)
        response = self.client.post(
            change_url(task), self.task_data(title="Renommée", status=TaskStatus.DONE)
        )
        self.assertRedirects(response, changelist_url("task"))
        task.refresh_from_db()
        self.assertEqual(task.title, "Renommée")
        self.assertIsNotNone(task.completed_at)

    def test_assignee_outside_the_project_refused_under_the_field(self) -> None:
        self.client.force_login(self.bob)
        response = self.client.post(add_url("task"), self.task_data(assignee=str(self.dave.pk)))
        self.assertEqual(response.status_code, 200)
        form = response.context["adminform"].form
        self.assertEqual(form.errors["assignee"], [ASSIGNEE_NOT_MEMBER_MESSAGE])
        self.assertFalse(Task.objects.filter(title="Poser les étagères").exists())

    def run_action(self, action: str, *tasks: Task):
        return self.client.post(
            changelist_url("task"),
            {"action": action, "_selected_action": [str(task.pk) for task in tasks]},
        )

    def test_status_actions_follow_save(self) -> None:
        task = self.mine["task"]
        self.client.force_login(self.bob)
        response = self.run_action("mark_done", task)
        self.assertRedirects(response, changelist_url("task"))
        task.refresh_from_db()
        self.assertEqual(task.status, TaskStatus.DONE)
        self.assertIsNotNone(task.completed_at)
        self.assertEqual(len(self.messages_of(response, "success")), 1)
        self.run_action("mark_in_progress", task)
        task.refresh_from_db()
        self.assertEqual(task.status, TaskStatus.IN_PROGRESS)
        self.assertIsNone(task.completed_at)
        self.run_action("mark_done", task)
        self.run_action("mark_waiting", task)
        task.refresh_from_db()
        self.assertEqual(task.status, TaskStatus.WAITING)
        self.assertIsNone(task.completed_at)

    def test_completed_at_kept_when_marked_done_again(self) -> None:
        task = make_task(self.project, status=TaskStatus.DONE)
        first = task.completed_at
        self.client.force_login(self.bob)
        self.run_action("mark_done", task)
        task.refresh_from_db()
        self.assertEqual(task.completed_at, first)

    def test_tasks_of_a_read_only_project_skipped_with_a_warning(self) -> None:
        own = make_project(name="Projet de Carol", slug="projet-de-carol")
        make_membership(own, self.carol, ProjectRole.EDITOR)
        hers = make_task(own, title="Tâche de Carol")
        read_only = self.mine["task"]
        self.client.force_login(self.carol)
        response = self.run_action("mark_done", read_only, hers)
        hers.refresh_from_db()
        read_only.refresh_from_db()
        self.assertEqual(hers.status, TaskStatus.DONE)
        self.assertEqual(read_only.status, TaskStatus.TODO)
        self.assertIsNone(read_only.completed_at)
        (warning,) = self.messages_of(response, "warning")
        self.assertIn("1 tâche(s) ignorée(s)", warning)

    def test_status_actions_reserved_to_change_permission(self) -> None:
        owner = staff("frank", "view_task", "delete_task")
        make_membership(self.project, owner, ProjectRole.OWNER)
        self.client.force_login(owner)
        response = self.client.get(changelist_url("task"))
        choices = [name for name, _ in response.context["action_form"].fields["action"].choices]
        self.assertNotIn("mark_done", choices)
        self.run_action("mark_done", self.mine["task"])
        self.mine["task"].refresh_from_db()
        self.assertEqual(self.mine["task"].status, TaskStatus.TODO)


class SessionLogAdminTests(ChildAdminMixin, TestCase):
    def session_data(self, **overrides: str) -> dict[str, str]:
        data = {
            "project": str(self.project.pk),
            "date": "2026-12-13",
            "duration_minutes": "45",
            "summary": "Câblage du rack",
            "next_step": "",
        }
        data.update(overrides)
        return data

    def test_session_added_through_log_session(self) -> None:
        self.client.force_login(self.bob)
        response = self.client.post(
            add_url("sessionlog"), self.session_data(next_step="Étiqueter les câbles")
        )
        self.assertRedirects(response, changelist_url("sessionlog"))
        session = SessionLog.objects.get(summary="Câblage du rack")
        self.assertEqual(session.author, self.bob)
        self.assertEqual(session.date, date(2026, 12, 13))
        self.assertEqual(session.duration_minutes, 45)
        self.project.refresh_from_db()
        self.assertEqual(self.project.next_action, "Étiqueter les câbles")

    def test_next_action_unchanged_without_next_step(self) -> None:
        self.project.next_action = "Commander les vis"
        self.project.save()
        self.client.force_login(self.bob)
        self.client.post(add_url("sessionlog"), self.session_data())
        self.assertTrue(SessionLog.objects.filter(summary="Câblage du rack").exists())
        self.project.refresh_from_db()
        self.assertEqual(self.project.next_action, "Commander les vis")

    def test_author_cannot_be_posted(self) -> None:
        self.client.force_login(self.bob)
        self.client.post(add_url("sessionlog"), self.session_data(author=str(self.alice.pk)))
        self.assertEqual(SessionLog.objects.get(summary="Câblage du rack").author, self.bob)

    def test_zero_duration_refused(self) -> None:
        self.client.force_login(self.bob)
        response = self.client.post(add_url("sessionlog"), self.session_data(duration_minutes="0"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["adminform"].form.has_error("duration_minutes"))
        self.assertFalse(SessionLog.objects.filter(summary="Câblage du rack").exists())

    def test_editor_changes_a_session(self) -> None:
        session = self.mine["sessionlog"]
        self.client.force_login(self.bob)
        response = self.client.post(
            change_url(session), self.session_data(summary="Résumé corrigé")
        )
        self.assertRedirects(response, changelist_url("sessionlog"))
        session.refresh_from_db()
        self.assertEqual(session.summary, "Résumé corrigé")
        self.assertEqual(session.author, self.alice)


class DecisionAndLinkAdminTests(ChildAdminMixin, TestCase):
    def link_data(self, **overrides: str) -> dict[str, str]:
        data = {
            "project": str(self.project.pk),
            "task": "",
            "title": "Notice du switch",
            "url": "https://exemple.invalid/notice",
            "link_type": "",
            "notes": "",
        }
        data.update(overrides)
        return data

    def test_editor_adds_and_changes_a_decision(self) -> None:
        self.client.force_login(self.bob)
        data = {
            "project": str(self.project.pk),
            "title": "Baie 12U",
            "status": "PROPOSED",
            "context": "",
            "decision": "Une baie de 12U suffit.",
        }
        response = self.client.post(add_url("projectdecision"), data)
        self.assertRedirects(response, changelist_url("projectdecision"))
        decision = ProjectDecision.objects.get(title="Baie 12U")
        self.assertEqual(decision.author, self.bob)
        self.client.force_login(self.alice)
        self.client.post(change_url(decision), {**data, "status": "ACCEPTED"})
        decision.refresh_from_db()
        self.assertEqual(decision.status, "ACCEPTED")
        self.assertEqual(decision.author, self.bob)

    def test_editor_adds_a_link_to_a_task(self) -> None:
        task = self.mine["task"]
        self.client.force_login(self.bob)
        response = self.client.post(add_url("externallink"), self.link_data(task=str(task.pk)))
        self.assertRedirects(response, changelist_url("externallink"))
        link = ExternalLink.objects.get(title="Notice du switch")
        self.assertEqual(link.created_by, self.bob)
        self.assertEqual(link.task, task)

    def test_task_choices_limited_to_editable_projects(self) -> None:
        own = make_project(name="Projet de Carol", slug="projet-de-carol")
        make_membership(own, self.carol, ProjectRole.EDITOR)
        hers = make_task(own, title="Tâche de Carol")
        cases = [(self.bob, [self.mine["task"]]), (self.carol, [hers])]
        for user, expected in cases:
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(add_url("externallink"))
                form = response.context["adminform"].form
                self.assertEqual(list(form.fields["task"].queryset), expected)
                self.assertNotContains(response, "Tâche confidentielle")

    def test_task_of_another_project_refused_under_the_field(self) -> None:
        # bob also edits a second project: its task is offered, then refused.
        second = make_project(name="Second projet", slug="second-projet")
        make_membership(second, self.bob, ProjectRole.EDITOR)
        foreign = make_task(second, title="Tâche du second projet")
        self.client.force_login(self.bob)
        response = self.client.post(add_url("externallink"), self.link_data(task=str(foreign.pk)))
        self.assertEqual(response.status_code, 200)
        form = response.context["adminform"].form
        self.assertEqual(form.errors["task"], [TASK_OTHER_PROJECT_MESSAGE])
        self.assertFalse(ExternalLink.objects.filter(title="Notice du switch").exists())

    def test_task_of_a_non_member_project_refused(self) -> None:
        self.client.force_login(self.bob)
        response = self.client.post(
            add_url("externallink"), self.link_data(task=str(self.secret["task"].pk))
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["adminform"].form.has_error("task"))
        self.assertFalse(ExternalLink.objects.filter(title="Notice du switch").exists())


class ExternalLinkInlineTests(ChildAdminMixin, TestCase):
    def link_inline(self, user: AbstractUser):
        self.client.force_login(user)
        response = self.client.get(change_url(self.project))
        self.assertEqual(response.status_code, 200)
        return next(
            inline
            for inline in response.context["inline_admin_formsets"]
            if inline.formset.model is ExternalLink
        )

    def project_data(self, **overrides: str) -> dict[str, str]:
        """Change form of project A, no membership inline (no permission), links unchanged."""
        links = list(self.project.external_links.order_by("pk"))
        data = {
            "name": self.project.name,
            "slug": self.project.slug,
            "category": str(self.project.category_id),
            "status": self.project.status,
            "description": "",
            "next_action": "",
            "budget_limit": "",
            "target_date": "",
            "external_links-TOTAL_FORMS": str(len(links)),
            "external_links-INITIAL_FORMS": str(len(links)),
            "external_links-MIN_NUM_FORMS": "0",
            "external_links-MAX_NUM_FORMS": "1000",
        }
        for index, link in enumerate(links):
            prefix = f"external_links-{index}-"
            data[prefix + "id"] = str(link.pk)
            data[prefix + "project"] = str(self.project.pk)
            data[prefix + "title"] = link.title
            data[prefix + "url"] = link.url
            data[prefix + "link_type"] = ""
            data[prefix + "task"] = ""
        data.update(overrides)
        return data

    def test_editable_by_owner_and_editor_read_only_for_viewer(self) -> None:
        for user in [self.alice, self.bob]:
            with self.subTest(user=user.username):
                inline = self.link_inline(user)
                self.assertTrue(inline.has_add_permission)
                self.assertTrue(inline.has_change_permission)
                self.assertTrue(inline.has_delete_permission)
        inline = self.link_inline(self.carol)
        self.assertTrue(inline.has_view_permission)
        self.assertFalse(inline.has_add_permission)
        self.assertFalse(inline.has_change_permission)
        self.assertFalse(inline.has_delete_permission)

    def test_owner_without_link_permissions_reads_only(self) -> None:
        owner = staff("frank", "view_project", "change_project", "view_externallink")
        make_membership(self.project, owner, ProjectRole.OWNER)
        inline = self.link_inline(owner)
        self.assertTrue(inline.has_view_permission)
        self.assertFalse(inline.has_change_permission)

    def test_task_choices_are_the_tasks_of_the_project(self) -> None:
        make_task(self.other, title="Autre tâche secrète")
        inline = self.link_inline(self.bob)
        field = inline.formset.form.base_fields["task"]
        self.assertEqual(list(field.queryset), [self.mine["task"]])

    def test_editor_adds_a_link_inline(self) -> None:
        self.client.force_login(self.bob)
        data = self.project_data(
            **{
                "external_links-TOTAL_FORMS": "2",
                "external_links-1-project": str(self.project.pk),
                "external_links-1-title": "Datasheet",
                "external_links-1-url": "https://exemple.invalid/datasheet",
                "external_links-1-task": str(self.mine["task"].pk),
            }
        )
        response = self.client.post(change_url(self.project), data)
        self.assertRedirects(response, reverse("admin:projects_project_changelist"))
        link = ExternalLink.objects.get(title="Datasheet")
        self.assertEqual(link.created_by, self.bob)
        self.assertEqual(link.task, self.mine["task"])
        self.assertEqual(self.mine["externallink"].created_by, self.alice)

    def test_editor_deletes_a_link_inline(self) -> None:
        self.client.force_login(self.bob)
        data = self.project_data(**{"external_links-0-DELETE": "on"})
        response = self.client.post(change_url(self.project), data)
        self.assertRedirects(response, reverse("admin:projects_project_changelist"))
        self.assertFalse(ExternalLink.objects.filter(pk=self.mine["externallink"].pk).exists())
