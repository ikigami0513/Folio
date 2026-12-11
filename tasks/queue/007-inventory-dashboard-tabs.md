# Ticket 007 — Tableau de bord : onglets Finances / Inventaire et section Inventaire

- **Référence** : `docs/ROADMAP.md` ticket 007 / `docs/ARCHITECTURE_MASTER.md` sections 7.3 (« Section Dashboard Inventaire ») et 9 (menu et dashboard Unfold)
- **Mode recommandé** : `Autonome` (choix d'interface tranchés le 2026-12-11 : onglets par le serveur, liens « Stock bas » ; essai dans le navigateur avant fusion)
- **Durée de revue cible** : 20 minutes (essai dans le navigateur compris)

## Contexte & Relais
Le ticket 006 a livré `inventory/services/dashboard.py` : `get_inventory_dashboard_context(request)` renvoie `{"inventory_dashboard": InventoryDashboard}` (ou `{}` sans permission), avec `?inventory=all|<slug>` déjà interprété. `config/dashboard.py` n'assemble encore que la partie Finances (`get_budget_dashboard_context`), rendue par `templates/admin/index.html` → `budget/dashboard.html`.

## Objectif
Brancher la partie Inventaire sur `/admin/` : onglets Finances / Inventaire, gabarit de la section Inventaire (sélecteur, cartes KPI, répartition, stock bas, 15 derniers mouvements).

## Périmètre autorisé
* **À créer / modifier :**
  * `config/dashboard.py` (ajouter `get_inventory_dashboard_context`)
  * `templates/admin/index.html` (onglets, inclusion de chaque partie présente dans le contexte)
  * `inventory/templates/inventory/dashboard.html` (nouveau)
  * `inventory/tests/test_admin_dashboard.py` (nouveau), tests existants du dashboard budget si l'onglet change leur rendu
  * `docs/ARCHITECTURE_MASTER.md` section 9 (onglets en place : la phrase « Pas d'onglet tant que `budget` est la seule partie » devient fausse) et son journal (section 11)
  * `docs/ROADMAP.md` (cocher 007), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * `inventory/services/dashboard.py` (sauf bug avéré), `budget/templates/budget/dashboard.html`, `budget/dashboard.py`, modèles, migrations, autres services ; dépendances Poetry ; aucun JavaScript

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, précision numérique, aucune donnée personnelle en seed).
* **Onglets choisis par le serveur** (décision de `docs/ARCHITECTURE_MASTER.md` section 9, à suivre telle quelle) : `config/dashboard.py` construit `tabs_list` (entrées `title`, `link`, `active`, `has_permission=True`), un onglet par partie présente dans le contexte, dans l'ordre Finances (`finances`) puis Inventaire (`inventory`), et `active_tab`. `?tab=` absent, inconnu ou désignant une partie absente → premier onglet disponible. Chaque `link` garde la requête en cours et ne change que `tab` (`request.GET.copy()`, `urlencode()`), échappé dans le gabarit.
* `templates/admin/index.html` : `{% include "unfold/helpers/tab_list.html" %}` (seulement s'il y a au moins une partie), puis la seule partie active ; aucune partie → tableau de bord par défaut d'Unfold, comme aujourd'hui. Pas d'Alpine.js, pas de `x-show` : une seule partie dans le HTML.
* Le sélecteur d'inventaire porte un champ caché `tab=inventory`. Les liens et formulaires des Finances restent inchangés (onglet par défaut) ; ils perdent `?inventory=`, c'est accepté. La redirection de `pay_view` (`/admin/?period=…`) reste inchangée.
* Sélecteur : formulaire GET listant `inventories` (« Tous » + inventaires actifs), valeur courante `selected_slug` ; mention si `invalid_inventory`.
* Quantités affichées avec leur unité ; carte « Mouvements 7 derniers jours » et tableau des mouvements cachés si `can_view_movements` est faux ; liens vers les fiches d'articles et la liste filtrée « Stock bas ».
* Liens « Stock bas » **seulement là où ils sont exacts** : `LowStockFilter` (`inventory/admin.py`) compte aussi les articles inactifs et ceux des inventaires inactifs, contrairement à `search_inventory()`, et l'admin refuse un paramètre d'URL sans filtre correspondant. Liens vers la liste des articles avec `low_stock=yes&is_active__exact=1&inventory__id__exact=<pk>` :
  * sur le nombre « stock bas » de chaque ligne de la répartition ;
  * sur la carte « Alertes stock bas » quand un inventaire est choisi ;
  * **aucun lien** sur cette carte quand « Tous » est affiché.
  
  `LowStockFilter` n'est pas modifié.
* Classes CSS vérifiées dans le CSS précompilé d'Unfold (piège noté dans `CLAUDE.md`).

## Critères d'acceptation
* [ ] Superutilisateur : deux onglets, Finances par défaut, Inventaire par `?tab=inventory`.
* [ ] Utilisateur sans droit `budget` mais avec `inventory.view_inventoryitem` : seul l'onglet Inventaire.
* [ ] `?tab=` inconnu, ou désignant une partie sans droit : premier onglet disponible, sans erreur. Lien d'onglet : `?period=` et `?inventory=` conservés.
* [ ] L'onglet actif seul est rendu : `assertNotContains` sur un texte propre à l'autre partie.
* [ ] Chiffres, répartition, stock bas et mouvements rendus (`assertContains`) ; `?inventory=<slug>` limite l'affichage, slug inconnu signalé.
* [ ] Sans `view_stockmovement` : ni carte ni tableau des mouvements.
* [ ] Lien « Stock bas » d'une ligne de répartition et de la carte d'un inventaire choisi : la liste ouverte contient exactement les articles du tableau d'alertes de cet inventaire (article inactif et article d'un inventaire inactif en stock bas exclus) ; pas de lien sur la carte avec « Tous ».
* [ ] Nombre de requêtes de la page constant quand les données augmentent.
* [ ] Aucune migration nouvelle ; aucune régression sur la suite complète.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
