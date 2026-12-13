# Ticket 017 — App `projects` : admin des fournitures, colonne « budget fournitures » et `project` figé

- **Référence** : `docs/ROADMAP.md` ticket 017 / `docs/ARCHITECTURE_MASTER.md` sections 8.2 (`supplies.py`, `TAKEN_FROM_STOCK` réservé), 8.3 (`ProjectAdmin`, `SupplyItemAdmin`, objets rattachés à un projet), 9 (menu, groupe 5), journal du 2026-12-13
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Le ticket 016 a ajouté `ProjectChildAdminMixin` (`projects/admin.py`) : liste limitée aux projets accessibles, droits « permission Django ET rôle sur le projet parent », champ `project` limité à `get_editable_projects`, `delete_selected` refusé dès qu'un objet n'est pas modifiable. `TaskAdmin`, `SessionLogAdmin`, `ProjectDecisionAdmin`, `ExternalLinkAdmin` et `ExternalLinkInline` l'utilisent. Défaut relevé à la revue : `project` reste modifiable sur la page de modification, si bien qu'une tâche déplacée laisse ses liens dans l'ancien projet. Les services `create_supply`, `consume_supply_from_inventory`, `line_total` et `project_supply_totals` existent (`projects/services/supplies.py`), sans admin.

## Objectif
Ajouter `SupplyItemAdmin` (sur `ProjectChildAdminMixin`), ses trois actions et son entrée de menu, la colonne « Budget fournitures » de `ProjectAdmin` en nombre de requêtes constant, et figer `project` à la modification de tout objet rattaché à un projet.

## Périmètre autorisé
* **À créer / modifier :**
  * `projects/admin.py` (`SupplyItemAdmin`, colonne de `ProjectAdmin`, `get_readonly_fields` de `ProjectChildAdminMixin`)
  * `config/navigation.py` (entrée « Fournitures » après « Liens externes »)
  * `projects/tests/test_admin_supplies.py` (nouveau), `projects/tests/test_admin.py` (titres du menu, colonne), `projects/tests/test_admin_children.py` (`project` figé)
  * `docs/ROADMAP.md` (cocher 017), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * modèles, migrations, `permissions.py`, services de `projects` ; l'app `inventory` (seul `projects/services/supplies.py` l'importe ; l'admin passe par ses services) ; dashboard (018-019)

## Contraintes clés
* **`project` figé** : `ProjectChildAdminMixin.get_readonly_fields(request, obj)` ajoute `"project"` dès que `obj` existe (page d'ajout inchangée). Vaut pour les cinq admins du mixin.
* `SupplyItemAdmin(ProjectChildAdminMixin, ModelAdmin)` : ajout par `create_supply()` dans `save_model` (motif de `ProjectAdmin.save_model` : `concrete_fields` présents dans `cleaned_data`, puis recopie dans `obj`) ; `autocomplete_fields = ["inventory_item"]` ; `task` limité aux tâches des projets modifiables (comme `ExternalLinkAdmin`) ; filtre `project` en `RelatedOnlyFieldListFilter`.
* **`project` et `name` facultatifs à l'ajout seulement** : les champs du modèle sont obligatoires, donc `get_form` passe `required=False` sur ces deux champs du formulaire **de la page d'ajout** (le formulaire exclut alors de `full_clean()` un champ vide non requis) ; le service les complète. Une `ValidationError` du service (par exemple ni projet ni tâche) est rendue dans le formulaire, rien d'écrit.
* Colonnes : projet, nom, quantité + unité, statut (badge), stock disponible de l'article lié (`select_related`, jamais une requête par ligne), fournisseur (lien cliquable si `supplier_url`), total (`line_total`). Mise en forme des montants locale à `projects` : `projects` n'importe jamais `budget` (donc pas `euros`), le test de garde d'imports le vérifie.
* **Fourniture `TAKEN_FROM_STOCK`** : `status` absent des choix du formulaire ; `status` **et `inventory_item`** en lecture seule une fois ce statut atteint (`get_readonly_fields`) ; `quantity` reste modifiable.
* Actions (`permissions=...`, ligne par ligne, lignes d'un projet non modifiable ignorées avec avertissement, rôle lu une fois par projet) :
  * « Prélever dans l'inventaire (Stock) » par `consume_supply_from_inventory` : réservée à `change_supplyitem` **et** `inventory.change_inventoryitem` (méthode `has_consume_permission`, action absente sans l'une des deux, sur le motif de `has_attach_permission` de `budget/admin.py`) ; refus du service en message d'erreur, sans bloquer les autres lignes.
  * « Marquer comme Commandé », « Marquer comme Reçu » (`permissions=["change"]`, `save(update_fields=["status", "updated_at"])`) : lignes `TAKEN_FROM_STOCK` ignorées avec avertissement.
* `ProjectAdmin` : colonne « Budget fournitures » (`grand_total / budget_limit`) **calculée en Python** : `prefetch_related("supplies")` dans `get_queryset` (une requête fixe de plus), puis somme des `line_total(supply)` de `project.supplies.all()`. **Jamais d'annotation SQL** : sous SQLite, `Sum(quantity * prix)` passe par des flottants et l'arrondi ligne par ligne de `line_total` n'y est pas reproductible (piège « Somme de décimaux sous SQLite » de `CLAUDE.md`). Ne pas appeler `project_supply_totals` par ligne (une requête par projet). Sans budget : total seul.

## Critères d'acceptation
* [ ] Page de modification d'une tâche, séance, décision, lien ou fourniture : `project` affiché en lecture seule, absent du formulaire ; un POST qui le change ne déplace rien.
* [ ] Liste, accès, `delete_selected` et choix `project` / `task` des fournitures cloisonnés comme au ticket 016.
* [ ] Ajout sans `project` (déduit de la tâche) ni `name` (recopié de l'article) ; ni projet ni tâche → erreur affichée, rien d'écrit ; `TAKEN_FROM_STOCK` non proposé.
* [ ] Fourniture prélevée : `status` et `inventory_item` en lecture seule, `quantity` modifiable.
* [ ] Prélèvement : stock baissé, mouvement `PROJECT_USE`, statut posé ; stock insuffisant → message d'erreur, rien d'écrit ; action absente sans `inventory.change_inventoryitem` (et sans `change_supplyitem`).
* [ ] « Commandé » / « Reçu » : lignes prélevées ou non modifiables ignorées avec avertissement.
* [ ] Colonne « Budget fournitures » juste (budget absent, dépassé, totaux à arrondi par ligne comparés en `str()`) ; nombre de requêtes des deux listes constant (1 et 3 objets).
* [ ] Menu : entrée « Fournitures » à sa place, cachée sans permission, une seule active par page.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
