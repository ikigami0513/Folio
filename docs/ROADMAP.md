# ROADMAP — Extensions de Folio

Suite de la V1 (`ROADMAP.md` à la racine, terminée). Spécifications :
`docs/ARCHITECTURE_MASTER.md` sections 7 (`inventory`), 8 (`projects`) et 9 (interface).

Un ticket = une brique testée et relue d'un bloc ; on les prend dans l'ordre. Un ticket est
coché quand sa branche est fusionnée et la suite de tests verte. Le nom du fichier de ticket
est `NNN-<nom>.md` : `run_queue.py` prend les tickets par ordre alphabétique et en tire le nom
de branche.

Mode : **A** = autonome (`run_queue.py`), **I** = interactif (choix d'architecture ou d'interface).

## Préalable

- [ ] **000 — Mise en service du pipeline** (I) : `pytest`, `pytest-django` (configuration dans
  `pyproject.toml`) et Pillow installés ; `run_queue.py` branché sur `master` et fournissant une
  `SECRET_KEY` factice aux worktrees ; `.claude/` et `tasks/` exclus de l'image
  (`.dockerignore`) ; commande `claude` accessible dans le `PATH` ; le tout committé sur `master`.
  *Vérifié quand* `poetry run pytest` passe dans un worktree neuf et que
  `python3 scripts/run_queue.py --dry-run` aboutit.

## Extension 1 — `inventory`

- [x] **001 — `inventory-models-and-bins`** (A) : app `inventory` ; `Inventory`, `ItemCategory`,
  `InventoryItem` (contraintes, photo, documents) ; `normalize_bin_code()` ; migration.
- [ ] **002 — `inventory-stock-movements`** (A) : modèle `StockMovement` ; `adjust_stock()`,
  `InsufficientStockError`, création d'un article avec son mouvement `INITIAL`.
- [ ] **003 — `inventory-search`** (A) : `search_inventory()` (texte, inventaire, catégorie,
  préfixe de bac, état, en stock, stock bas).
- [ ] **004 — `inventory-admin-catalog`** (A) : `InventoryAdmin`, `ItemCategoryAdmin`,
  `InventoryItemAdmin` (colonnes, badges, filtres, recherche, quantité jamais modifiable
  directement) ; groupe « Inventaire & Stock » du menu latéral.
- [ ] **005 — `inventory-admin-stock`** (A) : actions « Retirer 1 unité » / « Ajouter 1 unité »,
  mouvements en ligne sur l'article, `StockMovementAdmin` en lecture seule.
- [ ] **006 — `inventory-dashboard-data`** (A) : `get_inventory_dashboard_context()` (indicateurs,
  répartition, stock bas, derniers mouvements), sans gabarit.
- [ ] **007 — `inventory-dashboard-tabs`** (I) : onglets Finances / Inventaire du tableau de
  bord, section Inventaire, sélecteur `?inventory=`.
- [ ] **008 — `inventory-acceptance`** (I) : recette manuelle de l'extension sur base vierge.

## Extension 2 — `projects`

- [ ] **009 — `projects-core-models`** (A) : app `projects` ; `ProjectCategory`, `Project`,
  `ProjectMembership` ; créateur ajouté en `OWNER`, dernier `OWNER` protégé ; migration.
- [ ] **010 — `projects-permissions`** (I) : `permissions.py` et matrice complète
  `OWNER` / `EDITOR` / `VIEWER` / non-membre, testée.
- [ ] **011 — `projects-tasks`** (A) : modèle `Task` (membre assigné, `completed_at` automatique).
- [ ] **012 — `projects-journal`** (A) : `SessionLog`, `ProjectDecision`, `ExternalLink` ;
  `log_session()` met à jour `next_action`.
- [ ] **013 — `projects-supplies`** (A) : modèle `SupplyItem`, prix et totaux par projet,
  dépassement de budget.
- [ ] **014 — `projects-inventory-bridge`** (A) : `consume_supply_from_inventory()` par
  `adjust_stock()`, atomique.
- [ ] **015 — `projects-admin-core`** (A) : `ProjectCategoryAdmin`, `ProjectAdmin` et ses membres,
  cloisonnés par permission ; groupe « Projets & Chantiers » du menu latéral.
- [ ] **016 — `projects-admin-tasks`** (A) : `TaskAdmin` et actions de statut, `SessionLogAdmin`,
  `ProjectDecisionAdmin`, `ExternalLinkAdmin` (et liens en ligne sur le projet), cloisonnés.
- [ ] **017 — `projects-admin-supplies`** (A) : `SupplyItemAdmin`, stock disponible, actions
  « Prélever dans l'inventaire », « Commandé », « Reçu ».
- [ ] **018 — `projects-dashboard-data`** (A) : `get_projects_dashboard_context()` (quatre blocs),
  limité aux projets accessibles, sans gabarit.
- [ ] **019 — `projects-dashboard-tab`** (I) : onglet Projets du tableau de bord et filtres
  « Que faire maintenant ? ».
- [ ] **020 — `projects-acceptance`** (I) : recette manuelle, dont le cloisonnement entre deux
  utilisateurs.

## Points à trancher

- **Avant 002** : `InsufficientStockError` hérite-t-elle de `ValidationError` ? La spec 7.2 dit
  `Exception`, mais la convention du projet veut des erreurs métier en `ValidationError`
  affichables dans l'admin.
- **Avant 002** : `StockMovement.item` est en `CASCADE` (spec 7.1), donc supprimer un article
  efface son historique ; à confirmer, ou passer en `PROTECT`.
