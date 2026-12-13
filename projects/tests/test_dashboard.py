"""Data of the Projects section of the dashboard (``get_projects_dashboard_context``).

Built through ``RequestFactory``: the context is tested without any template
(the section is rendered by ticket 019).
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import AbstractUser, Permission
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext

from projects.models import (
    DurationBucket,
    EnergyLevel,
    Project,
    ProjectRole,
    ProjectStatus,
    SessionLog,
    SupplyStatus,
    TaskPriority,
    TaskStatus,
)
from projects.services.dashboard import (
    NEXT_TASKS_LIMIT,
    ProjectCard,
    ProjectsDashboard,
    get_projects_dashboard_context,
)
from projects.tests.factories import (
    make_inventory_item,
    make_membership,
    make_project,
    make_supply,
    make_task,
    make_user,
)

ALL_MODELS = ("project", "task", "supplyitem", "sessionlog")


class DashboardMixin(TestCase):
    """Shared helpers; holds no ``test_*`` method."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = make_user("admin-fictif", is_superuser=True, is_staff=True)

    def context(self, user: AbstractUser | None = None, **params: str) -> dict:
        request = RequestFactory().get("/admin/", params)
        request.user = user or self.admin_user
        return get_projects_dashboard_context(request)

    def dashboard(self, user: AbstractUser | None = None, **params: str) -> ProjectsDashboard:
        return self.context(user, **params)["projects_dashboard"]

    def user_with(self, username: str, *codenames: str) -> AbstractUser:
        """A staff user holding exactly these ``projects`` permissions."""
        user = make_user(username, is_staff=True)
        user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="projects", codename__in=codenames
            )
        )
        return type(user).objects.get(pk=user.pk)  # fresh instance: empty permission cache

    def viewer(self, username: str = "lecteur-fictif", models: tuple[str, ...] = ALL_MODELS) -> AbstractUser:
        return self.user_with(username, *(f"view_{model}" for model in models))

    def card(self, dashboard: ProjectsDashboard, project: Project) -> ProjectCard:
        return next(card for card in dashboard.active_projects if card.project == project)

    def session(self, project: Project, day: date) -> SessionLog:
        return SessionLog.objects.create(
            project=project, author=self.admin_user, date=day, summary="Séance fictive"
        )


class AccessTests(DashboardMixin):
    def test_empty_context_without_project_permission(self) -> None:
        user = self.user_with("sans-droit", "view_task", "view_supplyitem")
        self.assertEqual(self.context(user), {})

    def test_change_permission_is_enough(self) -> None:
        user = self.user_with("modificateur", "change_project")
        self.assertIn("projects_dashboard", self.context(user))

    def test_inactive_user_gets_nothing(self) -> None:
        user = make_user("inactif", is_active=False, is_superuser=True)
        self.assertEqual(self.context(user), {})

    def test_empty_database(self) -> None:
        dashboard = self.dashboard()
        self.assertEqual(dashboard.active_projects, ())
        self.assertEqual(dashboard.next_tasks, ())
        self.assertEqual(dashboard.supplies_to_buy, ())
        self.assertEqual(dashboard.waiting_tasks, ())
        self.assertEqual(dashboard.invalid_filters, ())

    def test_non_member_sees_nothing_and_member_sees_own_project(self) -> None:
        mine = make_project(name="Mien", slug="mien")
        other = make_project(name="Autre", slug="autre")
        for project in (mine, other):
            make_task(project, title=f"Tâche {project.slug}")
            make_task(project, title=f"Attente {project.slug}", status=TaskStatus.WAITING)
            make_supply(project, name=f"Achat {project.slug}")
        user = self.viewer()
        make_membership(mine, user, ProjectRole.VIEWER)

        dashboard = self.dashboard(user)
        self.assertEqual([card.project for card in dashboard.active_projects], [mine])
        self.assertEqual([task.project for task in dashboard.next_tasks], [mine])
        self.assertEqual([task.project for task in dashboard.waiting_tasks], [mine])
        self.assertEqual([row.supply.project for row in dashboard.supplies_to_buy], [mine])

        outsider = self.viewer("etranger")
        dashboard = self.dashboard(outsider)
        self.assertEqual(dashboard.active_projects, ())
        self.assertEqual(dashboard.next_tasks, ())
        self.assertEqual(dashboard.waiting_tasks, ())
        self.assertEqual(dashboard.supplies_to_buy, ())

    def test_superuser_sees_every_active_project(self) -> None:
        make_project(name="B", slug="b")
        make_project(name="A", slug="a")
        names = [card.project.name for card in self.dashboard().active_projects]
        self.assertEqual(names, ["A", "B"])

    def test_non_active_projects_excluded_from_every_block(self) -> None:
        for status in ProjectStatus.values:
            if status == ProjectStatus.ACTIVE:
                continue
            project = make_project(name=status, slug=status.lower(), status=status)
            make_task(project)
            make_task(project, status=TaskStatus.WAITING)
            make_supply(project)
        dashboard = self.dashboard()
        self.assertEqual(dashboard.active_projects, ())
        self.assertEqual(dashboard.next_tasks, ())
        self.assertEqual(dashboard.waiting_tasks, ())
        self.assertEqual(dashboard.supplies_to_buy, ())


class ProjectCardTests(DashboardMixin):
    def test_card_figures(self) -> None:
        project = make_project(next_action="Commander les vis", budget_limit=Decimal("100.00"))
        make_task(project, status=TaskStatus.DONE)
        make_task(project, status=TaskStatus.DONE)
        make_task(project, status=TaskStatus.WAITING)
        make_task(project)
        self.session(project, date(2026, 11, 2))
        self.session(project, date(2026, 12, 1))
        self.session(project, date(2026, 10, 5))
        make_supply(project, quantity=Decimal("3.00"), estimated_unit_price=Decimal("10.33"))
        make_supply(project, status=SupplyStatus.RECEIVED, actual_unit_price=Decimal("50.00"))
        make_supply(project, status=SupplyStatus.TO_BUY)

        card = self.card(self.dashboard(), project)
        self.assertEqual(card.project.category.name, "Homelab")
        self.assertEqual(card.project.next_action, "Commander les vis")
        self.assertEqual((card.done_tasks, card.total_tasks), (2, 4))
        self.assertEqual(card.last_session_date, date(2026, 12, 1))
        # 3 × 10.33 = 30.99, + 50.00, + 0.00
        self.assertEqual(str(card.supply_total), "80.99")
        self.assertEqual(card.to_buy_count, 2)
        self.assertIs(card.is_over_budget, False)

    def test_empty_project(self) -> None:
        project = make_project()
        card = self.card(self.dashboard(), project)
        self.assertEqual((card.done_tasks, card.total_tasks), (0, 0))
        self.assertIsNone(card.last_session_date)
        self.assertEqual(str(card.supply_total), "0.00")
        self.assertEqual(card.to_buy_count, 0)
        self.assertIsNone(card.is_over_budget)

    def test_over_budget_is_strict(self) -> None:
        equal = make_project(name="Égal", slug="egal", budget_limit=Decimal("20.00"))
        over = make_project(name="Dépassé", slug="depasse", budget_limit=Decimal("20.00"))
        unbudgeted = make_project(name="Libre", slug="libre")
        make_supply(equal, quantity=Decimal("2.00"), estimated_unit_price=Decimal("10.00"))
        make_supply(over, quantity=Decimal("2.00"), estimated_unit_price=Decimal("10.01"))
        make_supply(unbudgeted, estimated_unit_price=Decimal("999.00"))

        dashboard = self.dashboard()
        self.assertIs(self.card(dashboard, equal).is_over_budget, False)
        self.assertIs(self.card(dashboard, over).is_over_budget, True)
        self.assertEqual(str(self.card(dashboard, over).supply_total), "20.02")
        self.assertIsNone(self.card(dashboard, unbudgeted).is_over_budget)
        self.assertEqual(str(self.card(dashboard, unbudgeted).supply_total), "999.00")

    def test_line_rounding(self) -> None:
        project = make_project(budget_limit=Decimal("0.02"))
        # 0.33 × 0.05 = 0.0165 → 0.02 per line (ROUND_HALF_UP), not 0.0330 → 0.03 in total.
        make_supply(project, quantity=Decimal("0.33"), estimated_unit_price=Decimal("0.05"))
        make_supply(project, quantity=Decimal("0.33"), estimated_unit_price=Decimal("0.05"))
        card = self.card(self.dashboard(), project)
        self.assertEqual(str(card.supply_total), "0.04")
        self.assertIs(card.is_over_budget, True)


class NextTasksTests(DashboardMixin):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.project = make_project()

    def titles(self, tasks) -> list[str]:
        return [task.title for task in tasks]

    def test_only_open_tasks(self) -> None:
        for status in TaskStatus.values:
            make_task(self.project, title=status, status=status)
        self.assertEqual(self.titles(self.dashboard().next_tasks), ["TODO", "IN_PROGRESS"])

    def test_sort_by_priority_rank_then_due_date_then_pk(self) -> None:
        make_task(self.project, title="moyenne", priority=TaskPriority.MEDIUM)
        make_task(self.project, title="basse", priority=TaskPriority.LOW)
        make_task(self.project, title="haute sans date", priority=TaskPriority.HIGH)
        make_task(
            self.project, title="haute tard", priority=TaskPriority.HIGH, due_date=date(2027, 2, 1)
        )
        make_task(
            self.project, title="haute tôt", priority=TaskPriority.HIGH, due_date=date(2027, 1, 1)
        )
        make_task(self.project, title="haute sans date 2", priority=TaskPriority.HIGH)
        self.assertEqual(
            self.titles(self.dashboard().next_tasks),
            ["haute tôt", "haute tard", "haute sans date", "haute sans date 2", "moyenne", "basse"],
        )

    def test_limit(self) -> None:
        for index in range(NEXT_TASKS_LIMIT + 2):
            make_task(self.project, title=f"t{index}")
        tasks = self.dashboard().next_tasks
        self.assertEqual(len(tasks), NEXT_TASKS_LIMIT)
        self.assertEqual(self.titles(tasks), [f"t{index}" for index in range(NEXT_TASKS_LIMIT)])

    def test_tasks_of_non_active_projects_excluded(self) -> None:
        paused = make_project(name="Pause", slug="pause", status=ProjectStatus.PAUSED)
        make_task(paused, title="en pause")
        make_task(self.project, title="active")
        self.assertEqual(self.titles(self.dashboard().next_tasks), ["active"])


class FilterTests(DashboardMixin):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        project = make_project()
        cls.me = cls.admin_user
        make_membership(project, cls.me, ProjectRole.OWNER)
        make_task(project, title="court facile à moi", duration_bucket=DurationBucket.MIN_15,
                  energy_level=EnergyLevel.LOW, assignee=cls.me)
        make_task(project, title="court facile", duration_bucket=DurationBucket.MIN_15,
                  energy_level=EnergyLevel.LOW)
        make_task(project, title="court dur à moi", duration_bucket=DurationBucket.MIN_15,
                  energy_level=EnergyLevel.HIGH, assignee=cls.me)
        make_task(project, title="long facile à moi", duration_bucket=DurationBucket.HOURS_2_PLUS,
                  energy_level=EnergyLevel.LOW, assignee=cls.me)

    def titles(self, **params: str) -> list[str]:
        return [task.title for task in self.dashboard(**params).next_tasks]

    def test_no_filter(self) -> None:
        self.assertEqual(len(self.titles()), 4)

    def test_duration(self) -> None:
        self.assertEqual(
            self.titles(duration="15M"), ["court facile à moi", "court facile", "court dur à moi"]
        )

    def test_energy(self) -> None:
        self.assertEqual(
            self.titles(energy="LOW"), ["court facile à moi", "court facile", "long facile à moi"]
        )

    def test_mine(self) -> None:
        self.assertEqual(
            self.titles(mine="1"), ["court facile à moi", "court dur à moi", "long facile à moi"]
        )

    def test_combined(self) -> None:
        self.assertEqual(
            self.titles(duration="15M", energy="LOW", mine="1"), ["court facile à moi"]
        )
        dashboard = self.dashboard(duration="15M", energy="LOW", mine="1")
        self.assertEqual(
            (dashboard.filters.duration, dashboard.filters.energy, dashboard.filters.mine),
            ("15M", "LOW", True),
        )
        self.assertEqual(dashboard.invalid_filters, ())

    def test_empty_values_ignored_without_flag(self) -> None:
        dashboard = self.dashboard(duration="", energy="", mine="")
        self.assertEqual(len(dashboard.next_tasks), 4)
        self.assertEqual(dashboard.invalid_filters, ())

    def test_unknown_values_ignored_and_flagged(self) -> None:
        dashboard = self.dashboard(duration="3H", energy="low", mine="oui")
        self.assertEqual(len(dashboard.next_tasks), 4)
        self.assertEqual(dashboard.invalid_filters, ("duration", "energy", "mine"))
        self.assertEqual(
            (dashboard.filters.duration, dashboard.filters.energy, dashboard.filters.mine),
            (None, None, False),
        )

    def test_unknown_value_keeps_other_filters(self) -> None:
        dashboard = self.dashboard(duration="15M", energy="EXTREME")
        self.assertEqual(len(dashboard.next_tasks), 3)
        self.assertEqual(dashboard.invalid_filters, ("energy",))


class SuppliesToBuyTests(DashboardMixin):
    def test_in_stock(self) -> None:
        project = make_project()
        enough = make_inventory_item("Vis", quantity=Decimal("5.00"))
        short = make_inventory_item("Écrou", quantity=Decimal("1.00"))
        inactive = make_inventory_item("Rondelle", quantity=Decimal("50.00"), is_active=False)
        make_supply(project, name="exact", inventory_item=enough, quantity=Decimal("5.00"))
        make_supply(project, name="insuffisant", inventory_item=short, quantity=Decimal("1.50"))
        make_supply(project, name="inactif", inventory_item=inactive)
        make_supply(project, name="sans article")
        make_supply(project, name="commandé", status=SupplyStatus.ORDERED)
        make_supply(project, name="reçu", status=SupplyStatus.RECEIVED)

        rows = self.dashboard().supplies_to_buy
        self.assertEqual(
            [(row.supply.name, row.in_stock) for row in rows],
            [("exact", True), ("insuffisant", False), ("inactif", False), ("sans article", None)],
        )

    def test_supplies_of_non_active_projects_excluded(self) -> None:
        make_supply(make_project(name="Idée", slug="idee", status=ProjectStatus.IDEA))
        self.assertEqual(self.dashboard().supplies_to_buy, ())


class WaitingTasksTests(DashboardMixin):
    def test_waiting_tasks_with_reason(self) -> None:
        project = make_project()
        make_task(project, title="attente", status=TaskStatus.WAITING, waiting_reason="Colis")
        make_task(project, title="à faire")
        tasks = self.dashboard().waiting_tasks
        self.assertEqual([(task.title, task.waiting_reason) for task in tasks], [("attente", "Colis")])


class BlockPermissionTests(DashboardMixin):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.project = make_project(budget_limit=Decimal("10.00"))
        make_task(cls.project)
        make_task(cls.project, status=TaskStatus.WAITING)
        make_supply(cls.project, estimated_unit_price=Decimal("20.00"))
        SessionLog.objects.create(
            project=cls.project, author=cls.admin_user, date=date(2026, 12, 1), summary="Séance"
        )

    def build(self, *models: str) -> tuple[ProjectsDashboard, list[str]]:
        user = self.viewer(f"lecteur-{'-'.join(models)}", ("project", *models))
        make_membership(self.project, user, ProjectRole.VIEWER)
        request = RequestFactory().get("/admin/")
        request.user = user
        with CaptureQueriesContext(connection) as ctx:
            dashboard = get_projects_dashboard_context(request)["projects_dashboard"]
        return dashboard, [query["sql"] for query in ctx.captured_queries]

    def assertNoQueryOn(self, queries: list[str], table: str) -> None:
        self.assertFalse([sql for sql in queries if table in sql], f"query on {table}")

    def test_without_task_permission(self) -> None:
        dashboard, queries = self.build("supplyitem", "sessionlog")
        self.assertFalse(dashboard.can_view_tasks)
        self.assertIsNone(dashboard.next_tasks)
        self.assertIsNone(dashboard.waiting_tasks)
        card = dashboard.active_projects[0]
        self.assertEqual((card.done_tasks, card.total_tasks), (None, None))
        self.assertIs(card.is_over_budget, True)
        self.assertEqual(card.last_session_date, date(2026, 12, 1))
        self.assertNoQueryOn(queries, "projects_task")

    def test_without_supply_permission(self) -> None:
        dashboard, queries = self.build("task", "sessionlog")
        self.assertFalse(dashboard.can_view_supplies)
        self.assertIsNone(dashboard.supplies_to_buy)
        card = dashboard.active_projects[0]
        self.assertIsNone(card.is_over_budget)
        self.assertIsNone(card.supply_total)
        self.assertIsNone(card.to_buy_count)
        self.assertEqual((card.done_tasks, card.total_tasks), (0, 2))
        self.assertEqual(len(dashboard.next_tasks), 1)
        self.assertNoQueryOn(queries, "projects_supplyitem")

    def test_without_session_permission(self) -> None:
        dashboard, queries = self.build("task", "supplyitem")
        self.assertFalse(dashboard.can_view_sessions)
        self.assertIsNone(dashboard.active_projects[0].last_session_date)
        self.assertEqual(len(dashboard.supplies_to_buy), 1)
        self.assertNoQueryOn(queries, "projects_sessionlog")

    def test_change_without_view_shows_blocks(self) -> None:
        user = self.user_with(
            "modificateur", "change_project", "change_task", "change_supplyitem", "change_sessionlog"
        )
        make_membership(self.project, user, ProjectRole.EDITOR)
        dashboard = self.dashboard(user)
        self.assertTrue(dashboard.can_view_tasks)
        self.assertTrue(dashboard.can_view_supplies)
        self.assertTrue(dashboard.can_view_sessions)
        card = dashboard.active_projects[0]
        self.assertEqual((card.done_tasks, card.total_tasks), (0, 2))
        self.assertEqual(card.to_buy_count, 1)
        self.assertEqual(card.last_session_date, date(2026, 12, 1))
        self.assertEqual(len(dashboard.next_tasks), 1)
        self.assertEqual(len(dashboard.waiting_tasks), 1)
        self.assertEqual(len(dashboard.supplies_to_buy), 1)


class QueryCountTests(DashboardMixin):
    def populate(self, count: int, user: AbstractUser) -> None:
        item = make_inventory_item(f"Vis {count}", quantity=Decimal("2.00"))
        for index in range(count):
            project = make_project(name=f"P{index}", slug=f"p{index}", budget_limit=Decimal("5.00"))
            make_membership(project, user, ProjectRole.EDITOR)
            make_task(project, status=TaskStatus.DONE)
            make_task(project, assignee=user)
            make_task(project, status=TaskStatus.WAITING)
            make_supply(project, inventory_item=item)
            make_supply(project, status=SupplyStatus.RECEIVED)
            self.session(project, date(2026, 12, index + 1))

    def count_queries(self, user: AbstractUser) -> int:
        request = RequestFactory().get("/admin/", {"mine": "1"})
        request.user = type(user).objects.get(pk=user.pk)
        with CaptureQueriesContext(connection) as ctx:
            dashboard = get_projects_dashboard_context(request)["projects_dashboard"]
            # Everything a template would read, without any further query.
            for card in dashboard.active_projects:
                (card.project.category.name, card.is_over_budget, card.last_session_date)
            for row in dashboard.supplies_to_buy:
                (row.supply.project.name, row.in_stock)
            for task in (*dashboard.next_tasks, *dashboard.waiting_tasks):
                (task.project.name, task.assignee)
        return len(ctx)

    def test_constant_with_one_and_three_projects(self) -> None:
        one = self.viewer("un-projet")
        self.populate(1, one)
        with_one = self.count_queries(one)

        Project.objects.all().delete()
        three = self.viewer("trois-projets")
        self.populate(3, three)
        with_three = self.count_queries(three)

        self.assertEqual(with_one, with_three)
        self.assertEqual(len(self.dashboard(three, mine="1").active_projects), 3)
