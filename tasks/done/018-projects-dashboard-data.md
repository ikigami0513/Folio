# Ticket 018 — App `projects` : données du tableau de bord Projets (quatre blocs, sans gabarit)

- **Référence** : `docs/ROADMAP.md` ticket 018 / `docs/ARCHITECTURE_MASTER.md` sections 8.2 (`dashboard.py`), 8.3 (« Section Dashboard Projets (4 blocs) »), 9 (dashboard modulaire)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Les tickets 015 à 017 ont livré l'admin cloisonné de `projects` (projets, tâches, journal, décisions, liens, fournitures) et la colonne « Budget fournitures » calculée en Python sur des fournitures préchargées. `inventory/services/dashboard.py` (dataclass figée, `get_inventory_dashboard_context(request)` → `{}` sans permission, nombre de requêtes fixe) sert de modèle. Aucun code de tableau de bord n'existe encore dans `projects`.

## Objectif
Créer `projects/services/dashboard.py` : `get_projects_dashboard_context(request)` qui renvoie `{"projects_dashboard": ProjectsDashboard}` (quatre blocs de la section 8.3), limité à `get_accessible_projects(request.user)`, en nombre de requêtes constant. Aucun gabarit, aucun branchement dans `config/dashboard.py` (ticket 019).

## Périmètre autorisé
* **À créer / modifier :**
  * `projects/services/dashboard.py` (nouveau)
  * `projects/tests/test_dashboard.py` (nouveau)
  * `docs/ROADMAP.md` (cocher 018), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * modèles, migrations, `permissions.py`, `admin.py`, autres services de `projects` ; `config/dashboard.py`, `templates/`, `config/navigation.py` (019) ; l'app `inventory` (le stock est lu par la relation `inventory_item`, sans import)

## Contraintes clés
* Lecture seule ; `projects/services/dashboard.py` n'importe ni `budget` ni `inventory` (seul `supplies.py` importe `inventory`).
* Filtres lus dans `request.GET` et validés : `duration` (valeurs de `DurationBucket`), `energy` (valeurs de `EnergyLevel`), `mine=1` (tâches dont l'utilisateur est responsable) ; valeur inconnue → filtre ignoré et signalé (`invalid_filters`), comme `dashboard_inventory`.
* Blocs :
  1. `active_projects` : projets `ACTIVE` accessibles, triés par nom ; par carte : catégorie, `next_action`, date de la dernière séance (`None` sans séance), tâches terminées / total, `is_over_budget` (règle stricte de `SupplyTotals`, `None` sans budget) et nombre de fournitures `TO_BUY`. Totaux par `line_total` sur des fournitures préchargées (jamais `Sum` SQL, jamais `project_supply_totals` par projet).
  2. `next_tasks` : tâches `TODO` / `IN_PROGRESS` des projets **actifs** accessibles, filtres appliqués, triées par priorité décroissante puis `due_date` (vides en dernier) puis `pk`, limitées à 15. `priority` est une chaîne (`LOW` / `MEDIUM` / `HIGH`) : un `order_by("-priority")` trierait par ordre alphabétique (`MEDIUM`, `LOW`, `HIGH`) ; ordonner par un rang explicite (`Case` / `When` → entier), testé avec les trois priorités.
  3. `supplies_to_buy` : fournitures `TO_BUY` des projets actifs, avec `in_stock` (`inventory_item` lié, actif, `quantity >= supply.quantity`), `None` sans article lié.
  4. `waiting_tasks` : tâches `WAITING` des projets actifs avec `waiting_reason`.
* `{}` si l'utilisateur n'a ni `view_project` ni `change_project` (règle `_can_view` du menu).
* **Permissions par bloc** (règle « permission Django ET rôle » de la section 8.2 ; motif de `can_view_movements` d'`inventory/services/dashboard.py`) : la dataclass porte `can_view_tasks`, `can_view_supplies`, `can_view_sessions` (permission `view` ou `change` de `task`, `supplyitem`, `sessionlog`). Sans `can_view_tasks` : `next_tasks` et `waiting_tasks` valent `None` et la progression des cartes aussi ; sans `can_view_supplies` : `supplies_to_buy`, `is_over_budget` et le nombre de `TO_BUY` des cartes valent `None` ; sans `can_view_sessions` : la date de la dernière séance vaut `None`. Dans chaque cas, **aucune requête** sur la table concernée (vérifié par `CaptureQueriesContext` sur le nom de la table). `None` (masqué) se distingue d'une liste vide (rien à afficher).
* Nombre de requêtes fixe (`prefetch_related` / `Prefetch`, sous-requête pour la dernière séance) ; testé avec 1 et 3 projets.

## Critères d'acceptation
* [ ] Contexte vide sans permission ; base vide → blocs vides sans erreur.
* [ ] Un non-membre ne voit rien d'un projet ; superuser voit tout ; projets non `ACTIVE` exclus des quatre blocs.
* [ ] Chaque chiffre d'une carte vérifié (progression, dernière séance, dépassement strict, `TO_BUY`), montants comparés en `str()`.
* [ ] Filtres `duration`, `energy`, `mine` seuls puis cumulés ; valeur inconnue ignorée et signalée ; tri et limite de 15.
* [ ] `in_stock` vrai / faux / `None` (article inactif, stock insuffisant, sans article).
* [ ] Sans permission sur `task`, `supplyitem` ou `sessionlog` : blocs et champs de carte concernés à `None`, aucune requête sur la table ; avec `change` sans `view` : visibles.
* [ ] Nombre de requêtes constant (1 et 3 projets), avec toutes les permissions.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
