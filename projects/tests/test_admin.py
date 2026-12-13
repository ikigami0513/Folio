"""Admin of the projects: Django permission AND role on the project (section 8.2)."""
from decimal import Decimal

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser, Permission
from django.contrib.messages import get_messages
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document
from projects.admin import ProjectAdmin
from projects.models import Project, ProjectMembership, ProjectRole, ProjectStatus, TaskStatus
from projects.services.projects import (
    LAST_OWNER_DEMOTION_MESSAGE,
    LAST_OWNER_REMOVAL_MESSAGE,
)
from projects.tests.factories import (
    make_category,
    make_link_type,
    make_membership,
    make_project,
    make_supply,
    make_task,
    make_user,
)

User = get_user_model()

CHANGELIST_URL = reverse("admin:projects_project_changelist")
ADD_URL = reverse("admin:projects_project_add")

PROJECT_PERMS = ("view_project", "change_project")
MEMBERSHIP_PERMS = (
    "view_projectmembership",
    "add_projectmembership",
    "change_projectmembership",
    "delete_projectmembership",
)


def change_url(project: Project) -> str:
    return reverse("admin:projects_project_change", args=[project.pk])


def delete_url(project: Project) -> str:
    return reverse("admin:projects_project_delete", args=[project.pk])


def staff(username: str, *codenames: str) -> AbstractUser:
    """Staff user holding exactly these permissions of the projects app."""
    user = make_user(username, is_staff=True)
    user.user_permissions.set(
        Permission.objects.filter(content_type__app_label="projects", codename__in=codenames)
    )
    return user


class ProjectAdminMixin:
    """Shared setup: project A (alice OWNER, bob EDITOR, carol VIEWER), project B (dave OWNER).

    Holds no ``test_*`` method, so nothing runs twice.
    """

    def setUp(self) -> None:
        super().setUp()
        all_perms = (*PROJECT_PERMS, "delete_project", "add_project", *MEMBERSHIP_PERMS)
        self.alice = staff("alice", *all_perms)
        self.bob = staff("bob", *all_perms)
        self.carol = staff("carol", *all_perms)
        self.dave = staff("dave", *all_perms)
        self.project = make_project(name="Rack fictif", slug="rack-fictif")
        self.other = make_project(name="Atelier secret", slug="atelier-secret")
        self.alice_membership = make_membership(self.project, self.alice, ProjectRole.OWNER)
        self.bob_membership = make_membership(self.project, self.bob, ProjectRole.EDITOR)
        self.carol_membership = make_membership(self.project, self.carol, ProjectRole.VIEWER)
        make_membership(self.other, self.dave, ProjectRole.OWNER)

    def listed(self) -> list[Project]:
        response = self.client.get(CHANGELIST_URL)
        self.assertEqual(response.status_code, 200)
        return list(response.context["cl"].result_list)

    def project_data(self, project: Project, **overrides: str) -> dict[str, str]:
        """Change form of the project with its membership rows unchanged."""
        memberships = list(project.memberships.order_by("pk"))
        data = {
            "name": project.name,
            "slug": project.slug,
            "category": str(project.category_id),
            "status": project.status,
            "description": project.description,
            "next_action": project.next_action,
            "budget_limit": "",
            "target_date": "",
            "memberships-TOTAL_FORMS": str(len(memberships)),
            "memberships-INITIAL_FORMS": str(len(memberships)),
            "memberships-MIN_NUM_FORMS": "0",
            "memberships-MAX_NUM_FORMS": "1000",
        }
        for index, membership in enumerate(memberships):
            prefix = f"memberships-{index}-"
            data[prefix + "id"] = str(membership.pk)
            data[prefix + "project"] = str(project.pk)
            data[prefix + "user"] = str(membership.user_id)
            data[prefix + "role"] = membership.role
        data.update(overrides)
        return data

    def row(self, membership: ProjectMembership) -> str:
        """Form prefix of a membership row (rows are sorted by pk)."""
        pks = list(
            ProjectMembership.objects.filter(project_id=membership.project_id)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        return f"memberships-{pks.index(membership.pk)}-"

    def role_of(self, membership: ProjectMembership) -> str:
        return ProjectMembership.objects.get(pk=membership.pk).role


class ProjectListTests(ProjectAdminMixin, TestCase):
    def test_members_see_their_projects_only(self) -> None:
        for user in [self.alice, self.bob, self.carol]:
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.listed(), [self.project])
        self.client.force_login(self.dave)
        self.assertEqual(self.listed(), [self.other])

    def test_non_member_with_view_permission_sees_nothing(self) -> None:
        self.client.force_login(staff("eve", "view_project"))
        self.assertEqual(self.listed(), [])

    def test_superuser_sees_everything(self) -> None:
        self.client.force_login(
            User.objects.create_superuser(username="admin", password="mot-de-passe-fictif")
        )
        self.assertEqual(self.listed(), [self.other, self.project])

    def test_open_tasks_column(self) -> None:
        for status in TaskStatus.values:
            make_task(self.project, status=status)
        self.client.force_login(
            User.objects.create_superuser(username="admin", password="mot-de-passe-fictif")
        )
        counts = {project.pk: project.open_tasks for project in self.listed()}
        self.assertEqual(counts, {self.project.pk: 3, self.other.pk: 0})

    def test_status_badge_covers_every_status(self) -> None:
        # A status missing from the mapping is shown as its raw code by Unfold.
        self.assertEqual(
            set(ProjectAdmin.status_display.label), set(ProjectStatus.values)
        )

    def test_status_badge_and_columns(self) -> None:
        self.project.next_action = "Brancher le switch"
        self.project.status = ProjectStatus.PAUSED
        self.project.save()
        self.client.force_login(self.alice)
        response = self.client.get(CHANGELIST_URL)
        self.assertContains(response, "En pause")
        self.assertContains(response, "Brancher le switch")
        self.assertContains(response, "Homelab")

    def test_query_count_is_constant(self) -> None:
        self.client.force_login(self.alice)
        make_task(self.project)
        make_supply(self.project, estimated_unit_price=Decimal("2.00"))
        self.client.get(CHANGELIST_URL)  # fills the one-off caches
        with CaptureQueriesContext(connection) as one_project:
            self.client.get(CHANGELIST_URL)
        # Read now: the capture slices the live query log, cleared by the next request.
        expected = len(one_project)
        for number in range(2):
            project = make_project(name=f"Projet {number}", slug=f"projet-{number}")
            make_membership(project, self.alice, ProjectRole.OWNER)
            make_task(project)
            make_task(project, status=TaskStatus.DONE)
            make_supply(project, estimated_unit_price=Decimal("1.00"))
            make_supply(project, actual_unit_price=Decimal("3.00"))
        self.assertEqual(len(self.listed()), 3)
        with self.assertNumQueries(expected):
            self.client.get(CHANGELIST_URL)


class SupplyBudgetColumnTests(ProjectAdminMixin, TestCase):
    """Column « Budget fournitures »: line totals summed in Python, never in SQL."""

    def column(self) -> dict[int, tuple[str, str]]:
        """Badge key and text of each listed project, from the prefetched supplies."""
        self.client.force_login(self.alice)
        model_admin = ProjectAdmin(Project, admin.site)
        return {
            project.pk: model_admin.supply_budget_display(project) for project in self.listed()
        }

    def test_total_alone_without_budget(self) -> None:
        make_supply(self.project, quantity=Decimal("2.00"), estimated_unit_price=Decimal("10.25"))
        self.assertEqual(self.column(), {self.project.pk: ("none", "20,50 €")})

    def test_no_supply(self) -> None:
        self.project.budget_limit = Decimal("100.00")
        self.project.save()
        self.assertEqual(
            self.column(), {self.project.pk: ("within", "0,00 € / 100,00 €")}
        )

    def test_budget_exactly_spent_is_not_exceeded(self) -> None:
        self.project.budget_limit = Decimal("20.00")
        self.project.save()
        make_supply(self.project, quantity=Decimal("2.00"), actual_unit_price=Decimal("10.00"))
        self.assertEqual(
            self.column(), {self.project.pk: ("within", "20,00 € / 20,00 €")}
        )

    def test_exceeded_budget(self) -> None:
        self.project.budget_limit = Decimal("20.00")
        self.project.save()
        make_supply(self.project, quantity=Decimal("2.00"), actual_unit_price=Decimal("10.01"))
        self.assertEqual(
            self.column(), {self.project.pk: ("over", "20,02 € / 20,00 €")}
        )

    def test_each_line_rounded_before_the_sum(self) -> None:
        # 0.33 × 0.05 = 0.0165 → 0.02 per line, 0.06 for three lines; the raw
        # product summed then rounded would give 0.05.
        self.project.budget_limit = Decimal("0.05")
        self.project.save()
        for _ in range(3):
            make_supply(
                self.project, quantity=Decimal("0.33"), estimated_unit_price=Decimal("0.05")
            )
        (key, text), = self.column().values()
        self.assertEqual(key, "over")
        self.assertEqual(str(text), "0,06 € / 0,05 €")

    def test_column_rendered_in_the_list(self) -> None:
        make_supply(self.project, quantity=Decimal("3.00"), estimated_unit_price=Decimal("1.50"))
        self.client.force_login(self.alice)
        response = self.client.get(CHANGELIST_URL)
        self.assertContains(response, "Budget fournitures")
        self.assertContains(response, "4,50 €")


class ProjectAccessTests(ProjectAdminMixin, TestCase):
    def test_non_member_is_redirected_without_the_name(self) -> None:
        self.client.force_login(self.alice)
        response = self.client.get(change_url(self.other))
        self.assertRedirects(response, reverse("admin:index"))
        followed = self.client.get(change_url(self.other), follow=True)
        self.assertNotContains(followed, "Atelier secret")
        self.assertContains(followed, "existe pas")

    def test_viewer_reads_only(self) -> None:
        self.client.force_login(self.carol)
        response = self.client.get(change_url(self.project))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["has_change_permission"])
        data = self.project_data(self.project, name="Renommé")
        self.assertEqual(self.client.post(change_url(self.project), data).status_code, 403)
        self.project.refresh_from_db()
        self.assertEqual(self.project.name, "Rack fictif")

    def test_editor_changes_the_project(self) -> None:
        self.client.force_login(self.bob)
        data = self.project_data(self.project, next_action="Commander les câbles")
        response = self.client.post(change_url(self.project), data)
        self.assertRedirects(response, CHANGELIST_URL)
        self.project.refresh_from_db()
        self.assertEqual(self.project.next_action, "Commander les câbles")

    def test_editor_cannot_delete(self) -> None:
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(delete_url(self.project)).status_code, 403)
        self.assertEqual(
            self.client.post(delete_url(self.project), {"post": "yes"}).status_code, 403
        )
        self.assertTrue(Project.objects.filter(pk=self.project.pk).exists())

    def test_editor_with_delete_permission_refused_by_bulk_action(self) -> None:
        self.client.force_login(self.bob)
        for extra in [{}, {"post": "yes"}]:
            with self.subTest(confirmed=bool(extra)):
                response = self.client.post(
                    CHANGELIST_URL,
                    {
                        "action": "delete_selected",
                        "_selected_action": [str(self.project.pk)],
                        **extra,
                    },
                )
                self.assertEqual(response.status_code, 403)
        self.assertTrue(Project.objects.filter(pk=self.project.pk).exists())

    def test_bulk_action_refused_if_one_project_is_not_deletable(self) -> None:
        mine = make_project(name="Le mien", slug="le-mien")
        make_membership(mine, self.bob, ProjectRole.OWNER)
        self.client.force_login(self.bob)
        response = self.client.post(
            CHANGELIST_URL,
            {
                "action": "delete_selected",
                "_selected_action": [str(mine.pk), str(self.project.pk)],
                "post": "yes",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Project.objects.filter(pk__in=[mine.pk, self.project.pk]).count(), 2)

    def test_owner_deletes(self) -> None:
        self.client.force_login(self.alice)
        response = self.client.post(delete_url(self.project), {"post": "yes"})
        self.assertRedirects(response, CHANGELIST_URL)
        self.assertFalse(Project.objects.filter(pk=self.project.pk).exists())

    def test_owner_deletes_by_bulk_action(self) -> None:
        self.client.force_login(self.alice)
        self.client.post(
            CHANGELIST_URL,
            {
                "action": "delete_selected",
                "_selected_action": [str(self.project.pk)],
                "post": "yes",
            },
        )
        self.assertFalse(Project.objects.filter(pk=self.project.pk).exists())

    def test_owner_without_django_permission_cannot_change(self) -> None:
        owner = staff("frank", "view_project")
        make_membership(self.project, owner, ProjectRole.OWNER)
        self.client.force_login(owner)
        response = self.client.get(change_url(self.project))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["has_change_permission"])
        data = self.project_data(self.project, name="Renommé")
        self.assertEqual(self.client.post(change_url(self.project), data).status_code, 403)
        self.project.refresh_from_db()
        self.assertEqual(self.project.name, "Rack fictif")


class ProjectAddTests(TestCase):
    def setUp(self) -> None:
        self.user = staff("alice", "add_project", "view_project", "change_project")
        self.category = make_category()
        self.client.force_login(self.user)

    def data(self, **overrides: str) -> dict[str, str]:
        data = {
            "name": "Rack fictif",
            "slug": "rack-fictif",
            "category": str(self.category.pk),
            "status": ProjectStatus.ACTIVE,
            "description": "",
            "next_action": "",
            "budget_limit": "",
            "target_date": "",
        }
        data.update(overrides)
        return data

    def test_creator_becomes_owner(self) -> None:
        response = self.client.post(ADD_URL, self.data())
        self.assertRedirects(response, CHANGELIST_URL)
        project = Project.objects.get()
        membership = ProjectMembership.objects.get()
        self.assertEqual(membership.project, project)
        self.assertEqual(membership.user, self.user)
        self.assertEqual(membership.role, ProjectRole.OWNER)

    def test_invalid_project_writes_nothing(self) -> None:
        make_project(slug="rack-fictif")
        response = self.client.post(ADD_URL, self.data())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["adminform"].form.has_error("slug"))
        self.assertEqual(Project.objects.count(), 1)
        self.assertFalse(ProjectMembership.objects.exists())

    def test_negative_budget_writes_nothing(self) -> None:
        response = self.client.post(ADD_URL, self.data(budget_limit="-0.01"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Project.objects.exists())

    def test_add_page_has_no_membership_inline(self) -> None:
        response = self.client.get(ADD_URL)
        self.assertEqual(response.context["inline_admin_formsets"], [])


class ProjectAddDocumentsTests(TemporaryMediaTestCase):
    def test_documents_linked_after_creation(self) -> None:
        user = staff("alice", "add_project", "view_project", "change_project")
        self.client.force_login(user)
        document = make_document(uploaded_by=user)
        response = self.client.post(
            ADD_URL,
            {
                "name": "Notice",
                "slug": "notice",
                "category": str(make_category().pk),
                "status": ProjectStatus.ACTIVE,
                "documents": [str(document.pk)],
            },
        )
        self.assertRedirects(response, CHANGELIST_URL)
        self.assertEqual(list(Project.objects.get().documents.all()), [document])


class MembershipInlineTests(ProjectAdminMixin, TestCase):
    def inline(self, user: AbstractUser):
        self.client.force_login(user)
        response = self.client.get(change_url(self.project))
        self.assertEqual(response.status_code, 200)
        (inline,) = response.context["inline_admin_formsets"]
        return inline

    def post(self, **overrides: str):
        return self.client.post(change_url(self.project), self.project_data(self.project, **overrides))

    def errors(self, response) -> list[str]:
        return [
            str(message)
            for message in get_messages(response.wsgi_request)
            if message.level_tag == "error"
        ]

    def test_only_the_owner_may_edit(self) -> None:
        owner_inline = self.inline(self.alice)
        self.assertTrue(owner_inline.has_change_permission)
        self.assertTrue(owner_inline.has_add_permission)
        self.assertTrue(owner_inline.has_delete_permission)
        for user in [self.bob, self.carol]:
            with self.subTest(user=user.username):
                inline = self.inline(user)
                self.assertTrue(inline.has_view_permission)
                self.assertFalse(inline.has_change_permission)
                self.assertFalse(inline.has_add_permission)
                self.assertFalse(inline.has_delete_permission)

    def test_owner_without_membership_permissions_cannot_edit(self) -> None:
        owner = staff("frank", *PROJECT_PERMS, "view_projectmembership")
        make_membership(self.project, owner, ProjectRole.OWNER)
        inline = self.inline(owner)
        self.assertTrue(inline.has_view_permission)
        self.assertFalse(inline.has_change_permission)

    def test_inline_hidden_without_membership_view_permission(self) -> None:
        owner = staff("frank", *PROJECT_PERMS)
        make_membership(self.project, owner, ProjectRole.OWNER)
        self.client.force_login(owner)
        response = self.client.get(change_url(self.project))
        self.assertEqual(response.context["inline_admin_formsets"], [])

    def test_editor_post_changes_no_role(self) -> None:
        self.client.force_login(self.bob)
        response = self.post(**{self.row(self.carol_membership) + "role": ProjectRole.OWNER})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.role_of(self.carol_membership), ProjectRole.VIEWER)

    def test_valid_role_change_applied(self) -> None:
        self.client.force_login(self.alice)
        response = self.post(**{self.row(self.carol_membership) + "role": ProjectRole.EDITOR})
        self.assertRedirects(response, CHANGELIST_URL)
        self.assertEqual(self.role_of(self.carol_membership), ProjectRole.EDITOR)
        self.assertEqual(self.errors(response), [])

    def test_user_of_existing_row_cannot_change(self) -> None:
        self.client.force_login(self.alice)
        self.post(**{self.row(self.carol_membership) + "user": str(self.dave.pk)})
        self.assertEqual(
            ProjectMembership.objects.get(pk=self.carol_membership.pk).user, self.carol
        )
        self.assertFalse(self.project.memberships.filter(user=self.dave).exists())

    def test_demoting_last_owner_refused_in_message(self) -> None:
        self.client.force_login(self.alice)
        response = self.post(
            **{
                self.row(self.alice_membership) + "role": ProjectRole.EDITOR,
                self.row(self.carol_membership) + "role": ProjectRole.EDITOR,
            }
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.role_of(self.alice_membership), ProjectRole.OWNER)
        # The other row is still written.
        self.assertEqual(self.role_of(self.carol_membership), ProjectRole.EDITOR)
        (error,) = self.errors(response)
        self.assertIn(LAST_OWNER_DEMOTION_MESSAGE, error)

    def test_removing_last_owner_refused_in_message(self) -> None:
        self.client.force_login(self.alice)
        response = self.post(**{self.row(self.alice_membership) + "DELETE": "on"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(ProjectMembership.objects.filter(pk=self.alice_membership.pk).exists())
        (error,) = self.errors(response)
        self.assertIn(LAST_OWNER_REMOVAL_MESSAGE, error)

    def test_handing_over_ownership_in_one_submission(self) -> None:
        self.client.force_login(self.alice)
        self.post(
            **{
                self.row(self.alice_membership) + "role": ProjectRole.EDITOR,
                self.row(self.bob_membership) + "role": ProjectRole.OWNER,
            }
        )
        self.assertEqual(self.role_of(self.alice_membership), ProjectRole.EDITOR)
        self.assertEqual(self.role_of(self.bob_membership), ProjectRole.OWNER)

    def test_removing_a_member_clears_its_tasks(self) -> None:
        task = make_task(self.project, assignee=self.bob)
        self.client.force_login(self.alice)
        response = self.post(**{self.row(self.bob_membership) + "DELETE": "on"})
        self.assertRedirects(response, CHANGELIST_URL)
        self.assertFalse(ProjectMembership.objects.filter(pk=self.bob_membership.pk).exists())
        task.refresh_from_db()
        self.assertIsNone(task.assignee)

    def test_adding_a_member(self) -> None:
        self.client.force_login(self.alice)
        data = self.project_data(self.project)
        data.update(
            {
                "memberships-TOTAL_FORMS": "4",
                "memberships-3-project": str(self.project.pk),
                "memberships-3-user": str(self.dave.pk),
                "memberships-3-role": ProjectRole.VIEWER,
            }
        )
        response = self.client.post(change_url(self.project), data)
        self.assertRedirects(response, CHANGELIST_URL)
        added = ProjectMembership.objects.get(project=self.project, user=self.dave)
        self.assertEqual(added.role, ProjectRole.VIEWER)

    def test_adding_an_existing_member_refused(self) -> None:
        self.client.force_login(self.alice)
        data = self.project_data(self.project)
        data.update(
            {
                "memberships-TOTAL_FORMS": "4",
                "memberships-3-project": str(self.project.pk),
                "memberships-3-user": str(self.carol.pk),
                "memberships-3-role": ProjectRole.OWNER,
            }
        )
        self.client.post(change_url(self.project), data)
        self.assertEqual(self.project.memberships.filter(user=self.carol).count(), 1)
        self.assertEqual(self.role_of(self.carol_membership), ProjectRole.VIEWER)


class ReferenceAdminTests(TestCase):
    def setUp(self) -> None:
        self.client.force_login(
            User.objects.create_superuser(username="admin", password="mot-de-passe-fictif")
        )

    def test_pages_search_and_filter(self) -> None:
        make_category("Électronique")
        make_link_type("Fiche technique")
        cases = [
            ("projectcategory", "Électronique"),
            ("linktype", "Fiche technique"),
        ]
        for model_name, name in cases:
            with self.subTest(model=model_name):
                url = reverse(f"admin:projects_{model_name}_changelist")
                self.assertContains(self.client.get(url, {"q": name[:4]}), name)
                self.assertContains(self.client.get(url, {"is_active__exact": "1"}), name)
                self.assertEqual(
                    self.client.get(reverse(f"admin:projects_{model_name}_add")).status_code,
                    200,
                )


class SidebarProjectsGroupTests(TestCase):
    TITLES = [
        "Projets",
        "Tâches",
        "Journal de séances",
        "Décisions",
        "Liens externes",
        "Fournitures",
        "Catégories de projets",
        "Types de liens",
    ]
    VIEW_PERMS = (
        "view_project",
        "view_task",
        "view_sessionlog",
        "view_projectdecision",
        "view_externallink",
        "view_supplyitem",
        "view_projectcategory",
        "view_linktype",
    )

    @staticmethod
    def entries(response) -> dict[str, dict]:
        group = next(
            group
            for group in response.context["sidebar_navigation"]
            if group["title"] == "Projets & Chantiers"
        )
        return {item["title"]: item for item in group["items"]}

    def test_entries_shown_with_permissions(self) -> None:
        self.client.force_login(staff("alice", *self.VIEW_PERMS))
        entries = self.entries(self.client.get(reverse("admin:index")))
        self.assertEqual(list(entries), self.TITLES)
        for title, entry in entries.items():
            with self.subTest(title=title):
                self.assertTrue(entry["has_permission"])
                self.assertEqual(self.client.get(entry["link"]).status_code, 200)

    def test_entries_hidden_without_permission(self) -> None:
        self.client.force_login(staff("alice"))
        entries = self.entries(self.client.get(reverse("admin:index")))
        for title in self.TITLES:
            with self.subTest(title=title):
                self.assertFalse(entries[title]["has_permission"])

    def test_only_the_current_entry_is_active(self) -> None:
        self.client.force_login(staff("alice", *self.VIEW_PERMS))
        for title, entry in self.entries(self.client.get(reverse("admin:index"))).items():
            with self.subTest(page=title):
                on_page = self.entries(self.client.get(entry["link"]))
                active = [name for name, item in on_page.items() if item["active"]]
                self.assertEqual(active, [title])
