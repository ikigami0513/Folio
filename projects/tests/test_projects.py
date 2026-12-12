"""Project services: creator as OWNER, last OWNER protected."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document
from projects.models import Project, ProjectMembership, ProjectRole
from projects.services.projects import (
    DOCUMENTS_NOT_ACCEPTED_MESSAGE,
    LAST_OWNER_DEMOTION_MESSAGE,
    LAST_OWNER_REMOVAL_MESSAGE,
    MEMBERSHIP_NOT_FOUND_MESSAGE,
    change_member_role,
    create_project,
    remove_member,
)
from projects.tests.factories import (
    make_category,
    make_membership,
    make_project,
    make_task,
    make_user,
)


class CreateProjectTests(TestCase):
    def setUp(self) -> None:
        self.user = make_user()
        self.category = make_category()

    def test_creator_becomes_owner(self) -> None:
        project = create_project(
            created_by=self.user,
            name="Rack fictif",
            slug="rack-fictif",
            category=self.category,
            budget_limit=Decimal("250.00"),
        )
        project.refresh_from_db()
        self.assertEqual(project.name, "Rack fictif")
        self.assertEqual(str(project.budget_limit), "250.00")
        membership = ProjectMembership.objects.get()
        self.assertEqual(membership.project, project)
        self.assertEqual(membership.user, self.user)
        self.assertEqual(membership.role, ProjectRole.OWNER)

    def test_duplicate_slug_writes_nothing(self) -> None:
        make_project(slug="doublon")
        with self.assertRaises(ValidationError) as context:
            create_project(
                created_by=self.user, name="Autre", slug="doublon", category=self.category
            )
        self.assertIn("slug", context.exception.message_dict)
        self.assertEqual(Project.objects.count(), 1)
        self.assertFalse(ProjectMembership.objects.exists())

    def test_missing_category_writes_nothing(self) -> None:
        with self.assertRaises(ValidationError) as context:
            create_project(created_by=self.user, name="Sans catégorie", slug="sans")
        self.assertIn("category", context.exception.message_dict)
        self.assertFalse(Project.objects.exists())
        self.assertFalse(ProjectMembership.objects.exists())

    def test_documents_not_accepted(self) -> None:
        with self.assertRaisesMessage(TypeError, DOCUMENTS_NOT_ACCEPTED_MESSAGE):
            create_project(
                created_by=self.user,
                name="Avec documents",
                slug="avec-documents",
                category=self.category,
                documents=[],
            )
        self.assertFalse(Project.objects.exists())


class CreateProjectDocumentsTests(TemporaryMediaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = make_user()

    def test_documents_attached_afterwards(self) -> None:
        project = create_project(
            created_by=self.user, name="Notice", slug="notice", category=make_category()
        )
        document = make_document(uploaded_by=self.user)
        project.documents.add(document)
        self.assertEqual(list(document.projects.all()), [project])


class MembershipServiceTestCase(TestCase):
    """Shared setup: one project with a single OWNER and one EDITOR.

    Holds no ``test_*`` method, so its subclasses never run anything twice.
    """

    def setUp(self) -> None:
        self.project = make_project()
        self.owner = make_membership(self.project, make_user("alice"), ProjectRole.OWNER)
        self.editor = make_membership(self.project, make_user("bob"), ProjectRole.EDITOR)

    def assertRole(self, membership: ProjectMembership, role: str) -> None:
        """Compare the role stored in the database, not the instance's."""
        self.assertEqual(ProjectMembership.objects.get(pk=membership.pk).role, role)


class ChangeMemberRoleTests(MembershipServiceTestCase):
    def test_demoting_last_owner_refused(self) -> None:
        for role in [ProjectRole.EDITOR, ProjectRole.VIEWER]:
            with self.subTest(role=role):
                with self.assertRaisesMessage(ValidationError, LAST_OWNER_DEMOTION_MESSAGE):
                    change_member_role(membership=self.owner, role=role)
                self.assertRole(self.owner, ProjectRole.OWNER)

    def test_demoting_owner_accepted_with_two_owners(self) -> None:
        change_member_role(membership=self.editor, role=ProjectRole.OWNER)
        updated = change_member_role(membership=self.owner, role=ProjectRole.VIEWER)
        self.assertEqual(updated.role, ProjectRole.VIEWER)
        self.assertRole(self.owner, ProjectRole.VIEWER)
        self.assertRole(self.editor, ProjectRole.OWNER)

    def test_keeping_last_owner_as_owner_accepted(self) -> None:
        change_member_role(membership=self.owner, role=ProjectRole.OWNER)
        self.assertRole(self.owner, ProjectRole.OWNER)

    def test_changing_non_owner_accepted(self) -> None:
        change_member_role(membership=self.editor, role=ProjectRole.VIEWER)
        self.assertRole(self.editor, ProjectRole.VIEWER)

    def test_unknown_role_refused(self) -> None:
        with self.assertRaises(ValidationError) as context:
            change_member_role(membership=self.editor, role="ADMIN")
        self.assertIn("role", context.exception.message_dict)
        self.assertRole(self.editor, ProjectRole.EDITOR)

    def test_owners_of_another_project_do_not_count(self) -> None:
        other = make_project(name="Autre", slug="autre")
        make_membership(other, make_user("carol"), ProjectRole.OWNER)
        with self.assertRaisesMessage(ValidationError, LAST_OWNER_DEMOTION_MESSAGE):
            change_member_role(membership=self.owner, role=ProjectRole.EDITOR)

    def test_stale_instance_does_not_bypass_check(self) -> None:
        # Stale copy: bob was an EDITOR when it was read, then became the only
        # OWNER (alice demoted after bob's promotion).
        stale_bob = ProjectMembership.objects.get(pk=self.editor.pk)
        change_member_role(membership=self.editor, role=ProjectRole.OWNER)
        change_member_role(membership=self.owner, role=ProjectRole.EDITOR)
        self.assertEqual(stale_bob.role, ProjectRole.EDITOR)
        with self.assertRaisesMessage(ValidationError, LAST_OWNER_DEMOTION_MESSAGE):
            change_member_role(membership=stale_bob, role=ProjectRole.VIEWER)
        self.assertRole(self.editor, ProjectRole.OWNER)

    def test_stale_owner_count_does_not_bypass_check(self) -> None:
        # alice read while bob was also OWNER; bob demoted since.
        change_member_role(membership=self.editor, role=ProjectRole.OWNER)
        stale_alice = ProjectMembership.objects.get(pk=self.owner.pk)
        change_member_role(membership=self.editor, role=ProjectRole.EDITOR)
        with self.assertRaisesMessage(ValidationError, LAST_OWNER_DEMOTION_MESSAGE):
            change_member_role(membership=stale_alice, role=ProjectRole.VIEWER)
        self.assertRole(self.owner, ProjectRole.OWNER)

    def test_deleted_membership_refused(self) -> None:
        stale = ProjectMembership.objects.get(pk=self.editor.pk)
        remove_member(membership=self.editor)
        with self.assertRaisesMessage(ValidationError, MEMBERSHIP_NOT_FOUND_MESSAGE):
            change_member_role(membership=stale, role=ProjectRole.VIEWER)


class RemoveMemberTests(MembershipServiceTestCase):
    def test_removing_last_owner_refused(self) -> None:
        with self.assertRaisesMessage(ValidationError, LAST_OWNER_REMOVAL_MESSAGE):
            remove_member(membership=self.owner)
        self.assertRole(self.owner, ProjectRole.OWNER)

    def test_removing_owner_accepted_with_two_owners(self) -> None:
        change_member_role(membership=self.editor, role=ProjectRole.OWNER)
        remove_member(membership=self.owner)
        self.assertFalse(ProjectMembership.objects.filter(pk=self.owner.pk).exists())

    def test_removing_non_owner_accepted(self) -> None:
        remove_member(membership=self.editor)
        self.assertEqual(list(self.project.memberships.all()), [self.owner])

    def test_stale_instance_does_not_bypass_check(self) -> None:
        stale_bob = ProjectMembership.objects.get(pk=self.editor.pk)
        change_member_role(membership=self.editor, role=ProjectRole.OWNER)
        remove_member(membership=self.owner)
        self.assertEqual(stale_bob.role, ProjectRole.EDITOR)
        with self.assertRaisesMessage(ValidationError, LAST_OWNER_REMOVAL_MESSAGE):
            remove_member(membership=stale_bob)
        self.assertRole(self.editor, ProjectRole.OWNER)

    def test_already_removed_refused(self) -> None:
        stale = ProjectMembership.objects.get(pk=self.editor.pk)
        remove_member(membership=self.editor)
        with self.assertRaisesMessage(ValidationError, MEMBERSHIP_NOT_FOUND_MESSAGE):
            remove_member(membership=stale)

    def test_removed_member_tasks_lose_their_assignee(self) -> None:
        bob = self.editor.user
        alice = self.owner.user
        own_task = make_task(self.project, title="De bob", assignee=bob)
        other_member_task = make_task(self.project, title="D'alice", assignee=alice)
        elsewhere = make_project(name="Ailleurs", slug="ailleurs")
        make_membership(elsewhere, bob, ProjectRole.OWNER)
        other_project_task = make_task(elsewhere, title="Ailleurs", assignee=bob)
        remove_member(membership=self.editor)
        own_task.refresh_from_db()
        other_member_task.refresh_from_db()
        other_project_task.refresh_from_db()
        self.assertIsNone(own_task.assignee)
        self.assertEqual(other_member_task.assignee, alice)
        self.assertEqual(other_project_task.assignee, bob)
        own_task.full_clean()

    def test_refused_removal_keeps_assignees(self) -> None:
        task = make_task(self.project, assignee=self.owner.user)
        with self.assertRaisesMessage(ValidationError, LAST_OWNER_REMOVAL_MESSAGE):
            remove_member(membership=self.owner)
        task.refresh_from_db()
        self.assertEqual(task.assignee, self.owner.user)

    def test_deleting_project_stays_possible(self) -> None:
        self.project.delete()
        self.assertFalse(ProjectMembership.objects.exists())
