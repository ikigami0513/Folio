"""Per-project rights: full role matrix, join pitfall, freshness, query counts."""
from django.contrib.auth.models import AnonymousUser
from django.db.models import QuerySet
from django.test import TestCase

from projects.models import Project, ProjectMembership, ProjectRole
from projects.permissions import (
    can_delete_project,
    can_edit_project,
    can_manage_members,
    can_view_project,
    get_accessible_projects,
    get_editable_projects,
    get_role,
)
from projects.services.projects import change_member_role
from projects.tests.factories import make_membership, make_project, make_user

OWNER = ProjectRole.OWNER
EDITOR = ProjectRole.EDITOR
VIEWER = ProjectRole.VIEWER


class PermissionMatrixTests(TestCase):
    """Two projects; every case checked on both, so nothing leaks across.

    ``abri``: alice OWNER, bob EDITOR, carol VIEWER, erin OWNER but inactive.
    ``banc``: dave OWNER, carol EDITOR. root is a superuser member of nothing.
    carol is ``VIEWER`` of ``abri`` where bob is ``EDITOR``: the join pitfall.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.abri = make_project(name="Abri", slug="abri")
        cls.banc = make_project(name="Banc", slug="banc")
        cls.alice = make_user("alice")
        cls.bob = make_user("bob")
        cls.carol = make_user("carol")
        cls.dave = make_user("dave")
        cls.erin = make_user("erin", is_active=False)
        cls.root = make_user("root", is_superuser=True, is_staff=True)
        cls.anonymous = AnonymousUser()
        make_membership(cls.abri, cls.alice, OWNER)
        make_membership(cls.abri, cls.bob, EDITOR)
        make_membership(cls.abri, cls.carol, VIEWER)
        make_membership(cls.abri, cls.erin, OWNER)
        make_membership(cls.banc, cls.dave, OWNER)
        make_membership(cls.banc, cls.carol, EDITOR)

    def expected(self) -> dict[str, tuple[object, dict[str, str | None], list[str], list[str]]]:
        """User label → (user, role per project, accessible slugs, editable slugs)."""
        return {
            "owner": (self.alice, {"abri": OWNER, "banc": None}, ["abri"], ["abri"]),
            "editor": (self.bob, {"abri": EDITOR, "banc": None}, ["abri"], ["abri"]),
            "viewer": (
                self.carol,
                {"abri": VIEWER, "banc": EDITOR},
                ["abri", "banc"],
                ["banc"],
            ),
            "non-member": (self.dave, {"abri": None, "banc": OWNER}, ["banc"], ["banc"]),
            "superuser": (self.root, {"abri": None, "banc": None}, ["abri", "banc"], ["abri", "banc"]),
            "inactive owner": (self.erin, {"abri": None, "banc": None}, [], []),
            "anonymous": (self.anonymous, {"abri": None, "banc": None}, [], []),
        }

    def projects(self) -> dict[str, Project]:
        return {"abri": self.abri, "banc": self.banc}

    def test_get_role(self) -> None:
        for label, (user, roles, _, _) in self.expected().items():
            for slug, project in self.projects().items():
                with self.subTest(user=label, project=slug):
                    self.assertEqual(get_role(user, project), roles[slug])

    def test_can_functions(self) -> None:
        full = {"view": True, "edit": True, "manage": True, "delete": True}
        none = {"view": False, "edit": False, "manage": False, "delete": False}
        by_role = {
            OWNER: full,
            EDITOR: {"view": True, "edit": True, "manage": False, "delete": False},
            VIEWER: {"view": True, "edit": False, "manage": False, "delete": False},
            None: none,
        }
        functions = {
            "view": can_view_project,
            "edit": can_edit_project,
            "manage": can_manage_members,
            "delete": can_delete_project,
        }
        for label, (user, roles, _, _) in self.expected().items():
            for slug, project in self.projects().items():
                rights = full if label == "superuser" else by_role[roles[slug]]
                for right, function in functions.items():
                    with self.subTest(user=label, project=slug, right=right):
                        self.assertIs(function(user, project), rights[right])

    def test_accessible_and_editable_projects(self) -> None:
        for label, (user, _, accessible, editable) in self.expected().items():
            with self.subTest(user=label, queryset="accessible"):
                result = get_accessible_projects(user)
                self.assertIsInstance(result, QuerySet)
                self.assertEqual([p.slug for p in result], accessible)
            with self.subTest(user=label, queryset="editable"):
                result = get_editable_projects(user)
                self.assertIsInstance(result, QuerySet)
                self.assertEqual([p.slug for p in result], editable)

    def test_viewer_not_editable_because_of_another_editor(self) -> None:
        self.assertFalse(get_editable_projects(self.carol).filter(pk=self.abri.pk).exists())
        self.assertFalse(can_edit_project(self.carol, self.abri))

    def test_inactive_superuser_has_no_access(self) -> None:
        sleeping_root = make_user("sleeping-root", is_superuser=True, is_active=False)
        self.assertFalse(can_view_project(sleeping_root, self.abri))
        self.assertFalse(can_delete_project(sleeping_root, self.abri))
        self.assertFalse(get_accessible_projects(sleeping_root).exists())
        self.assertFalse(get_editable_projects(sleeping_root).exists())

    def test_superuser_role_is_real_membership(self) -> None:
        make_membership(self.banc, self.root, VIEWER)
        self.assertEqual(get_role(self.root, self.banc), VIEWER)
        self.assertTrue(can_delete_project(self.root, self.banc))


class FreshRoleTests(TestCase):
    def test_role_read_again_after_change(self) -> None:
        project = make_project()
        user = make_user()
        make_membership(project, make_user("owner"), OWNER)
        membership = make_membership(project, user, EDITOR)
        loaded_project = Project.objects.get(pk=project.pk)
        self.assertEqual(get_role(user, loaded_project), EDITOR)
        self.assertTrue(can_edit_project(user, loaded_project))

        change_member_role(membership=membership, role=VIEWER)

        self.assertEqual(membership.role, EDITOR)  # Stale instance, untouched.
        self.assertEqual(get_role(user, loaded_project), VIEWER)
        self.assertFalse(can_edit_project(user, loaded_project))

    def test_role_gone_after_membership_deleted(self) -> None:
        project = make_project()
        user = make_user()
        make_membership(project, user, VIEWER)
        self.assertTrue(can_view_project(user, project))
        ProjectMembership.objects.filter(user=user).delete()
        self.assertIsNone(get_role(user, project))
        self.assertFalse(can_view_project(user, project))


class QueryCountTests(TestCase):
    def setUp(self) -> None:
        self.user = make_user()
        self.root = make_user("root", is_superuser=True)
        self.inactive = make_user("erin", is_active=False)

    def add_projects(self, count: int, start: int = 0) -> None:
        for index in range(start, start + count):
            project = make_project(name=f"Projet {index}", slug=f"projet-{index}")
            make_membership(project, self.user, OWNER)

    def assert_one_query_per_evaluation(self, expected_count: int) -> None:
        for function in (get_accessible_projects, get_editable_projects):
            with self.subTest(function=function.__name__):
                with self.assertNumQueries(0):
                    queryset = function(self.user)  # Lazy: nothing run yet.
                with self.assertNumQueries(1):
                    self.assertEqual(len(list(queryset)), expected_count)

    def test_querysets_one_query_whatever_the_number_of_projects(self) -> None:
        self.add_projects(1)
        self.assert_one_query_per_evaluation(1)
        self.add_projects(2, start=1)
        self.assert_one_query_per_evaluation(3)

    def test_querysets_without_query_for_inactive(self) -> None:
        self.add_projects(1)
        for function in (get_accessible_projects, get_editable_projects):
            with self.subTest(function=function.__name__), self.assertNumQueries(0):
                self.assertEqual(list(function(self.inactive)), [])
                self.assertEqual(list(function(AnonymousUser())), [])

    def test_can_functions_query_counts(self) -> None:
        self.add_projects(1)
        project = Project.objects.get()
        functions = (can_view_project, can_edit_project, can_manage_members, can_delete_project)
        for function in functions:
            with self.subTest(function=function.__name__):
                with self.assertNumQueries(1):
                    self.assertTrue(function(self.user, project))
                with self.assertNumQueries(0):
                    self.assertTrue(function(self.root, project))
                with self.assertNumQueries(0):
                    self.assertFalse(function(self.inactive, project))
                    self.assertFalse(function(AnonymousUser(), project))

    def test_get_role_query_counts(self) -> None:
        self.add_projects(1)
        project = Project.objects.get()
        with self.assertNumQueries(1):
            self.assertEqual(get_role(self.user, project), OWNER)
        with self.assertNumQueries(0):
            self.assertIsNone(get_role(self.inactive, project))
            self.assertIsNone(get_role(AnonymousUser(), project))
