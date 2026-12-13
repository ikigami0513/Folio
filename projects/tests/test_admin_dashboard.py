"""Projects tab of the admin dashboard, through the test client.

The figures themselves are tested on the context (``test_dashboard.py``); here,
the tab, what the page renders, the filters form and the hidden blocks.
"""
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import AbstractUser, Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from projects.models import (
    DurationBucket,
    EnergyLevel,
    ProjectRole,
    ProjectStatus,
    SessionLog,
    SupplyStatus,
    TaskPriority,
    TaskStatus,
)
from projects.tests.factories import (
    make_category,
    make_inventory_item,
    make_membership,
    make_project,
    make_supply,
    make_task,
    make_user,
)

INDEX_URL = reverse("admin:index")
PROJECTS_TEMPLATE = "projects/dashboard.html"
OTHER_TEMPLATES = ("budget/dashboard.html", "inventory/dashboard.html")
NEXT_TASKS_TITLE = "Que faire maintenant ?"
SUPPLIES_TITLE = "Courses &amp; fournitures à acheter"
WAITING_TITLE = "En attente</h3>"
INVALID_FILTER_TEXT = "Valeur de filtre inconnue"
NBSP = " "
UNCHECKED_MINE = '<input type="checkbox" name="mine" value="1">'


class ProjectsPageMixin(TestCase):
    """Shared helpers; holds no ``test_*`` method."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = make_user("admin-fictif", is_superuser=True, is_staff=True)

    def user_with(self, username: str, *codenames: str) -> AbstractUser:
        """A staff user holding exactly these permissions (any app)."""
        user = make_user(username, is_staff=True)
        user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        return user

    def page(self, user: AbstractUser | None = None, **params: str):
        self.client.force_login(user or self.admin_user)
        response = self.client.get(INDEX_URL, params)
        self.assertEqual(response.status_code, 200)
        return response

    def tabs(self, response) -> list[tuple[str, bool]]:
        return [(tab["title"], tab["active"]) for tab in response.context["tabs_list"]]


class ProjectsTabTests(ProjectsPageMixin):
    def test_superuser_sees_the_projects_tab_last(self) -> None:
        response = self.page()
        self.assertEqual(
            self.tabs(response), [("Finances", True), ("Inventaire", False), ("Projets", False)]
        )
        self.assertTemplateNotUsed(response, PROJECTS_TEMPLATE)

    def test_projects_tab_renders_only_the_projects_part(self) -> None:
        response = self.page(tab="projects")
        self.assertEqual(response.context["active_tab"], "projects")
        self.assertTemplateUsed(response, PROJECTS_TEMPLATE)
        for template in OTHER_TEMPLATES:
            with self.subTest(template=template):
                self.assertTemplateNotUsed(response, template)
        self.assertContains(response, "Projets actifs")

    def test_view_or_change_project_is_enough(self) -> None:
        for codename in ("view_project", "change_project"):
            with self.subTest(codename=codename):
                response = self.page(self.user_with(f"lecteur-{codename}", codename))
                self.assertEqual(self.tabs(response), [("Projets", True)])
                self.assertTemplateUsed(response, PROJECTS_TEMPLATE)

    def test_no_tab_without_project_permission(self) -> None:
        user = self.user_with("sans-projet", "view_inventoryitem", "view_task", "view_supplyitem")
        response = self.page(user, tab="projects")
        self.assertEqual(self.tabs(response), [("Inventaire", True)])
        self.assertTemplateNotUsed(response, PROJECTS_TEMPLATE)

    def test_tab_links_keep_the_filters(self) -> None:
        response = self.page(tab="projects", duration="15M", energy="LOW", mine="1")
        links = {tab["title"]: tab["link"] for tab in response.context["tabs_list"]}
        for title, tab in (
            ("Finances", "finances"), ("Inventaire", "inventory"), ("Projets", "projects")
        ):
            with self.subTest(tab=tab):
                self.assertEqual(
                    parse_qs(urlsplit(links[title]).query),
                    {"duration": ["15M"], "energy": ["LOW"], "mine": ["1"], "tab": [tab]},
                )

    def test_filters_form_keeps_the_tab(self) -> None:
        response = self.page(tab="projects")
        self.assertContains(
            response, '<input type="hidden" name="tab" value="projects">', html=True
        )

    def test_empty_blocks_say_so(self) -> None:
        response = self.page(tab="projects")
        for text in (
            "Rien à suivre : aucun projet actif.",
            "Rien à faire avec ces filtres.",
            "Rien à acheter.",
            "Rien en attente.",
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)


class ProjectsDataMixin(ProjectsPageMixin):
    """One active project with every kind of data, and a paused one; no ``test_*`` method."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.project = make_project(
            name="Serveur fictif", slug="serveur-fictif", next_action="Brancher le disque",
            budget_limit=Decimal("20.00"), category=make_category("Homelab fictif"),
        )
        cls.paused = make_project(
            name="Projet en pause fictif", slug="pause-fictif", status=ProjectStatus.PAUSED
        )
        cls.quick = make_task(
            cls.project, title="Tâche rapide fictive", priority=TaskPriority.HIGH,
            duration_bucket=DurationBucket.MIN_15, energy_level=EnergyLevel.LOW,
            assignee=cls.admin_user, due_date=date(2026, 12, 20),
        )
        cls.long = make_task(
            cls.project, title="Tâche longue fictive", status=TaskStatus.IN_PROGRESS,
            duration_bucket=DurationBucket.MIN_30, energy_level=EnergyLevel.HIGH,
        )
        make_task(cls.project, title="Tâche terminée fictive", status=TaskStatus.DONE)
        cls.waiting = make_task(
            cls.project, title="Tâche bloquée fictive", status=TaskStatus.WAITING,
            waiting_reason="Livraison fictive",
        )
        make_task(cls.paused, title="Tâche du projet en pause fictive")
        SessionLog.objects.create(
            project=cls.project, author=cls.admin_user, date=date(2026, 12, 5),
            summary="Séance fictive",
        )
        cls.item = make_inventory_item("Vis fictive", quantity=Decimal("5.00"))
        cls.supply = make_supply(
            cls.project, name="Vis à acheter fictive", quantity=Decimal("3.00"), unit="pièce",
            estimated_unit_price=Decimal("10.00"), inventory_item=cls.item,
            status=SupplyStatus.TO_BUY,
        )
        cls.cable = make_supply(
            cls.project, name="Câble sans article fictif", status=SupplyStatus.TO_BUY
        )


class ProjectsSectionTests(ProjectsDataMixin):
    def test_four_blocks_with_their_data(self) -> None:
        response = self.page(tab="projects")
        for text in (
            # 1. Card.
            reverse("admin:projects_project_change", args=[self.project.pk]),
            "Homelab fictif",
            "Prochaine action : Brancher le disque",
            "Tâches terminées : 1 / 4",
            "Dernière séance : 05/12/2026",
            f"Budget dépassé : 30,00{NBSP}€ / 20,00{NBSP}€",
            "À acheter : 2",
            # 2. What to do now.
            NEXT_TASKS_TITLE,
            reverse("admin:projects_task_change", args=[self.quick.pk]),
            reverse("admin:projects_task_change", args=[self.long.pk]),
            "20/12/2026",
            "Haute",
            # 3. Supplies to buy.
            SUPPLIES_TITLE,
            reverse("admin:projects_supplyitem_change", args=[self.supply.pk]),
            "3 pièce",
            "Déjà en stock",
            "Câble sans article fictif",
            # 4. Waiting.
            WAITING_TITLE,
            reverse("admin:projects_task_change", args=[self.waiting.pk]),
            "Livraison fictive",
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)
        self.assertNotContains(response, "Projet en pause fictif")
        self.assertNotContains(response, "Tâche du projet en pause fictive")
        self.assertNotContains(response, "Tâche terminée fictive")

    def test_supply_not_covered_by_the_stock(self) -> None:
        make_supply(
            self.project, name="Vis en trop fictive", quantity=Decimal("6.00"),
            inventory_item=self.item, status=SupplyStatus.TO_BUY,
        )
        response = self.page(tab="projects")
        self.assertContains(response, "Stock insuffisant")

    def test_budget_within_limit(self) -> None:
        type(self.project).objects.filter(pk=self.project.pk).update(
            budget_limit=Decimal("30.00")
        )
        response = self.page(tab="projects")
        self.assertContains(response, f"Fournitures : 30,00{NBSP}€ / 30,00{NBSP}€")
        self.assertNotContains(response, "Budget dépassé")

    def test_project_without_budget_shows_the_total_only(self) -> None:
        type(self.project).objects.filter(pk=self.project.pk).update(budget_limit=None)
        response = self.page(tab="projects")
        self.assertContains(response, f"Fournitures : 30,00{NBSP}€</span>")

    def test_blocks_hidden_without_their_permission(self) -> None:
        user = self.user_with("lecteur-projet", "view_project")
        make_membership(self.project, user, ProjectRole.VIEWER)
        response = self.page(user, tab="projects")
        self.assertContains(response, "Serveur fictif")
        self.assertContains(response, "Prochaine action : Brancher le disque")
        for text in (
            NEXT_TASKS_TITLE,
            SUPPLIES_TITLE,
            WAITING_TITLE,
            "Tâches terminées",
            "Dernière séance",
            "Fournitures :",
            "Budget dépassé",
            "À acheter",
            "Rien à",
        ):
            with self.subTest(text=text):
                self.assertNotContains(response, text)

    def test_each_block_follows_its_own_permission(self) -> None:
        user = self.user_with("lecteur-fournitures", "view_project", "view_supplyitem")
        make_membership(self.project, user, ProjectRole.VIEWER)
        response = self.page(user, tab="projects")
        self.assertContains(response, SUPPLIES_TITLE)
        self.assertContains(response, "Budget dépassé")
        self.assertNotContains(response, NEXT_TASKS_TITLE)
        self.assertNotContains(response, WAITING_TITLE)
        self.assertNotContains(response, "Dernière séance")

    def test_non_member_sees_no_project_name(self) -> None:
        user = self.user_with(
            "non-membre", "view_project", "view_task", "view_supplyitem", "view_sessionlog"
        )
        response = self.page(user, tab="projects")
        self.assertContains(response, "Rien à suivre : aucun projet actif.")
        for text in (
            "Serveur fictif",
            "Tâche rapide fictive",
            "Vis à acheter fictive",
            "Tâche bloquée fictive",
        ):
            with self.subTest(text=text):
                self.assertNotContains(response, text)


class ProjectsFiltersTests(ProjectsDataMixin):
    def test_no_filter_by_default(self) -> None:
        response = self.page(tab="projects")
        self.assertContains(response, '<option value="">Toutes les durées</option>', html=True)
        self.assertContains(response, '<option value="">Toutes les énergies</option>', html=True)
        self.assertContains(response, UNCHECKED_MINE, html=True)
        self.assertNotContains(response, "selected")
        self.assertNotContains(response, INVALID_FILTER_TEXT)

    def test_choices_come_from_the_text_choices(self) -> None:
        response = self.page(tab="projects")
        for value, label in DurationBucket.choices + EnergyLevel.choices:
            with self.subTest(value=value):
                self.assertContains(response, f'<option value="{value}">{label}</option>', html=True)

    def test_duration_filter(self) -> None:
        response = self.page(tab="projects", duration="15M")
        self.assertContains(response, '<option value="15M" selected>15 minutes</option>', html=True)
        self.assertContains(response, "Tâche rapide fictive")
        self.assertNotContains(response, "Tâche longue fictive")

    def test_energy_filter(self) -> None:
        response = self.page(tab="projects", energy="HIGH")
        self.assertContains(response, '<option value="HIGH" selected>Élevée</option>', html=True)
        self.assertContains(response, "Tâche longue fictive")
        self.assertNotContains(response, "Tâche rapide fictive")

    def test_mine_filter(self) -> None:
        response = self.page(tab="projects", mine="1")
        self.assertContains(
            response, '<input type="checkbox" name="mine" value="1" checked>', html=True
        )
        self.assertContains(response, "Tâche rapide fictive")
        self.assertNotContains(response, "Tâche longue fictive")

    def test_cumulated_filters_with_no_result(self) -> None:
        response = self.page(tab="projects", duration="15M", energy="HIGH")
        self.assertContains(response, "Rien à faire avec ces filtres.")

    def test_unknown_value_is_reported_and_ignored(self) -> None:
        response = self.page(tab="projects", duration="3J", mine="oui")
        self.assertContains(response, f"{INVALID_FILTER_TEXT}, filtre ignoré : durée, mes tâches")
        self.assertContains(response, "Tâche rapide fictive")
        self.assertContains(response, "Tâche longue fictive")
        self.assertContains(response, UNCHECKED_MINE, html=True)


class ProjectsPageQueryCountTests(ProjectsPageMixin):
    def _populate(self, index: int) -> None:
        project = make_project(
            name=f"Projet fictif {index}", slug=f"projet-fictif-{index}",
            budget_limit=Decimal("10.00"),
        )
        make_task(project, title=f"Tâche fictive {index}")
        make_task(project, title=f"Tâche en attente fictive {index}", status=TaskStatus.WAITING)
        make_supply(
            project, name=f"Fourniture fictive {index}",
            inventory_item=make_inventory_item(f"Article fictif {index}"),
        )
        SessionLog.objects.create(
            project=project, author=self.admin_user, summary=f"Séance fictive {index}"
        )

    def _count_queries(self) -> int:
        self.client.force_login(self.admin_user)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(INDEX_URL, {"tab": "projects"})
        self.assertEqual(response.status_code, 200)
        return len(queries.captured_queries)

    def test_query_count_does_not_grow(self) -> None:
        self._populate(1)
        self._count_queries()  # warm-up: caches filled on the first request
        small = self._count_queries()
        for index in (2, 3):
            self._populate(index)
        self.assertEqual(self._count_queries(), small)
