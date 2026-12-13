# ROADMAP — Extensions de Folio

Suite de la V1 (`ROADMAP.md` à la racine, terminée). Spécifications :
`docs/ARCHITECTURE_MASTER.md` sections 7 (`inventory`), 8 (`projects`) et 9 (interface).

Un ticket = une brique testée et relue d'un bloc ; on les prend dans l'ordre. Un ticket est
coché quand sa branche est fusionnée et la suite de tests verte. Le nom du fichier de ticket
est `NNN-<nom>.md` : `run_queue.py` prend les tickets par ordre alphabétique et en tire le nom
de branche.

Mode : **A** = autonome (`run_queue.py`), **I** = interactif (choix d'architecture ou d'interface).

## Préalable

- [x] **000 — Mise en service du pipeline** (I) : `pytest`, `pytest-django` (configuration dans
  `pyproject.toml`) et Pillow installés ; `run_queue.py` branché sur `master` et fournissant une
  `SECRET_KEY` factice aux worktrees ; `.claude/` et `tasks/` exclus de l'image
  (`.dockerignore`) ; commande `claude` accessible dans le `PATH` ; le tout committé sur `master`.
  *Vérifié quand* `poetry run pytest` passe dans un worktree neuf et que
  `python3 scripts/run_queue.py --dry-run` aboutit.

## Extension 1 — `inventory`

- [x] **001 — `inventory-models-and-bins`** (A) : app `inventory` ; `Inventory`, `ItemCategory`,
  `InventoryItem` (contraintes, photo, documents) ; `normalize_bin_code()` ; migration.
- [x] **002 — `inventory-stock-movements`** (A) : modèle `StockMovement`, champ
  `InventoryItem.is_active` ; `adjust_stock()`,
  `InsufficientStockError`, création d'un article avec son mouvement `INITIAL`.
- [x] **003 — `inventory-search`** (A) : `search_inventory()` (texte, inventaire, catégorie,
  préfixe de bac, état, en stock, stock bas), articles actifs seulement.
- [x] **004 — `inventory-admin-catalog`** (A) : `InventoryAdmin`, `ItemCategoryAdmin`,
  `InventoryItemAdmin` (colonnes, badges, filtres, recherche, quantité jamais modifiable
  directement) ; groupe « Inventaire & Stock » du menu latéral.
- [x] **005 — `inventory-admin-stock`** (A) : page « Ajuster le stock » (quantité
  libre, comptage), actions « Retirer 1 unité » / « Ajouter 1 unité », mouvements en ligne sur l'article, `StockMovementAdmin` en lecture seule.
- [x] **006 — `inventory-dashboard-data`** (A) : `get_inventory_dashboard_context()` (indicateurs,
  répartition, stock bas, derniers mouvements), sans gabarit.
- [x] **007 — `inventory-dashboard-tabs`** (A) : onglets Finances / Inventaire du tableau de
  bord, section Inventaire, sélecteur `?inventory=`.
- [x] **008 — `inventory-acceptance`** (I) : recette manuelle de l'extension sur base vierge.
  Scénario dans `docs/RECETTE_INVENTORY.md` ; essai dans le navigateur reporté au déploiement
  sur le home lab (décision de l'auteur, 2026-12-11), tests automatisés verts.

## Extension 2 — `projects`

- [x] **009 — `projects-core-models`** (A) : app `projects` ; `ProjectCategory`, `Project`,
  `ProjectMembership` ; créateur ajouté en `OWNER`, dernier `OWNER` protégé ; migration.
- [x] **010 — `projects-permissions`** (A) : `permissions.py` et matrice complète
  `OWNER` / `EDITOR` / `VIEWER` / non-membre, testée. Passé de I à A le 2026-12-12 : la
  combinaison permissions Django / rôles est tranchée (`docs/ARCHITECTURE_MASTER.md` 8.2).
- [x] **011 — `projects-tasks`** (A) : modèle `Task` (membre assigné, `completed_at` automatique) ;
  points ouverts n° 1 et 2 tranchés le 2026-12-12 (`ProjectMembership.user` en `PROTECT`,
  `budget_limit >= 0`, `docs/ARCHITECTURE_MASTER.md` 8.1).
- [x] **012 — `projects-journal`** (A) : `SessionLog`, `ProjectDecision`, `ExternalLink` ;
  `log_session()` met à jour `next_action`.
- [x] **013 — `projects-supplies`** (A) : modèle `SupplyItem`, création par `create_supply()`,
  prix et totaux par projet, dépassement de budget.
- [x] **014 — `projects-inventory-bridge`** (A) : `consume_supply_from_inventory()` par
  `adjust_stock()`, atomique.
- [x] **015 — `projects-admin-core`** (A) : `ProjectCategoryAdmin`, `LinkTypeAdmin`, `ProjectAdmin` et ses membres,
  cloisonnés par permission ; groupe « Projets & Chantiers » du menu latéral ; `remove_member()`
  vide le responsable des tâches du membre retiré (point ouvert n° 3 tranché le 2026-12-12).
- [x] **016 — `projects-admin-tasks`** (A) : `TaskAdmin` et actions de statut, `SessionLogAdmin`,
  `ProjectDecisionAdmin`, `ExternalLinkAdmin` (et liens en ligne sur le projet), cloisonnés.
- [x] **017 — `projects-admin-supplies`** (A) : `SupplyItemAdmin`, stock disponible, actions
  « Prélever dans l'inventaire », « Commandé », « Reçu » ; colonne « budget fournitures » de
  `ProjectAdmin` ; `project` figé à la modification des objets rattachés à un projet.
- [x] **018 — `projects-dashboard-data`** (A) : `get_projects_dashboard_context()` (quatre blocs),
  limité aux projets accessibles, sans gabarit.
- [x] **019 — `projects-dashboard-tab`** (A) : onglet Projets du tableau de bord et filtres
  « Que faire maintenant ? ».
- [x] **020 — `projects-acceptance`** (I) : recette manuelle, dont le cloisonnement entre deux
  utilisateurs. Ignoré : pas de scénario écrit, essai directement au déploiement sur le home lab
  (décision de l'auteur, 2026-12-13), tests automatisés verts.
