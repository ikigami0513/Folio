# Ticket 013 — App `projects` : `SupplyItem`, `create_supply()`, prix de ligne et totaux par projet

- **Référence** : `docs/ROADMAP.md` ticket 013 / `docs/ARCHITECTURE_MASTER.md` sections 8.1 (`SupplyItem`), 8.2 (« Fournitures, budget & pont inventaire (`supplies.py`) », sans `consume_supply_from_inventory`, ticket 014) et journal (section 11, trois entrées du 2026-12-12 sur le ticket 013)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Les tickets 009 à 012 ont créé `ProjectCategory`, `Project` (`budget_limit` `NULL` ou `>= 0`), `ProjectMembership`, `Task`, les journaux (`SessionLog`, `ProjectDecision`, `LinkType` (modèle), `ExternalLink`) et `log_session()`. `TASK_OTHER_PROJECT_MESSAGE` existe déjà dans `projects/models.py` (utilisé par `ExternalLink.clean()`). Aucun admin n'existe encore.

## Objectif
Ajouter le modèle `SupplyItem` (migration `0004`) et, dans `projects/services/supplies.py`, le service de création `create_supply()` puis le calcul en `Decimal` du prix de chaque ligne et des totaux de fournitures d'un projet, avec le reste du budget et le dépassement.

## Périmètre autorisé
* **À créer / modifier :**
  * `projects/models.py` : `SupplyStatus` (classe de choix au niveau du module) + `SupplyItem`, constantes `QUANTITY_NOT_POSITIVE_MESSAGE` et `UNIT_PRICE_NEGATIVE_MESSAGE`
  * `projects/migrations/0004_*.py` (générée par `makemigrations projects`)
  * `projects/services/supplies.py` (nouveau) : `create_supply(**fields) -> SupplyItem`, `effective_unit_price(supply)`, `line_total(supply)`, `project_supply_totals(project)` → dataclass figée `SupplyTotals` (`total_to_buy`, `total_ordered`, `total_acquired`, `grand_total`, `budget_limit` stockés ; propriétés `budget_remaining` et `is_over_budget`)
  * `projects/tests/test_supplies.py` (nouveau), `projects/tests/factories.py` (`make_supply`, insertion directe sans le service, comme `make_task`)
  * `docs/ROADMAP.md` (cocher 013), `CLAUDE.md` (« Carte du code » : lignes `projects/...`)
* **Hors périmètre (ne PAS modifier) :**
  * `consume_supply_from_inventory()` et tout appel à `inventory.services` (ticket 014)
  * `Task`, `LinkType`, `ExternalLink`, `permissions.py`, `services/projects.py`, `services/sessions.py` ; admin, menu, dashboard
  * `accounts`, `documents`, `budget`, `inventory`, `config/`, `docs/ARCHITECTURE_MASTER.md`

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe : `projects` peut référencer `inventory`, jamais `budget` ; libellés et messages en français, en constantes `*_MESSAGE` ; argent en `Decimal`, `ROUND_HALF_UP`, aucun `float`, y compris dans les littéraux de tests).
* Champs, `on_delete` et `related_name` exactement comme la section 8.1 : `project` en `CASCADE` `"supplies"` ; `inventory_item` = `ForeignKey("inventory.InventoryItem")` (chaîne, aucun import de modèle d'`inventory`) en `SET_NULL` `"project_supplies"` ; `task` en `SET_NULL` `"supplies"` ; `quantity` par défaut `Decimal("1.00")` ; `status` par défaut `TO_BUY` ; tri par défaut `["pk"]` ; `__str__` = `name`.
* **Validation par champ et en base** (section 8.1, sur le modèle de `Project.budget_limit`) :
  * `quantity` : `MinValueValidator(Decimal("0.01"), message=QUANTITY_NOT_POSITIVE_MESSAGE)` et `CheckConstraint` `supplyitem_quantity_positive` (`Q(quantity__gt=0)`).
  * `estimated_unit_price` et `actual_unit_price` : `MinValueValidator(Decimal("0.00"), message=UNIT_PRICE_NEGATIVE_MESSAGE)` et contraintes `supplyitem_estimated_unit_price_not_negative` / `supplyitem_actual_unit_price_not_negative` (`>= 0` ou `NULL`).
  * Chaque contrainte porte `violation_error_message` = le message de son champ.
* **`SupplyItem.clean()`** : uniquement la tâche d'un autre projet, si `task_id` **et** `project_id` sont renseignés → `ValidationError({"task": TASK_OTHER_PROJECT_MESSAGE})` (réutilisé, pas redéfini), testée sur les identifiants comme `ExternalLink.clean()`. **Aucun remplissage automatique dans le modèle** (ni `clean()`, ni `full_clean()`, ni `save()`).
* **`create_supply(**fields)`**, seul chemin de création (comme `create_item` d'`inventory`) ; dans un `transaction.atomic()` :
  1. si `project` est absent ou `None` et `task` donnée → `project = task.project` ;
  2. si `name` est absent ou vide (`""`, cas du formulaire d'admin) et `inventory_item` donné → `name = inventory_item.name` ;
  3. une valeur donnée n'est jamais remplacée (un `project` différent de celui de la tâche est refusé par `clean()`, pas corrigé) ;
  4. `full_clean()` puis `save()` ; aucun contrôle de droits. Rien d'écrit si la validation échoue.
* **Calculs** (section 8.2) : `effective_unit_price` = `actual_unit_price` sinon `estimated_unit_price` sinon `Decimal("0.00")` ; `line_total` = `(quantity * effective_unit_price).quantize(Decimal("0.01"), ROUND_HALF_UP)` ; `total_acquired` = `RECEIVED` + `TAKEN_FROM_STOCK` ; `grand_total` = `total_to_buy + total_ordered + total_acquired` ; `budget_remaining` = `budget_limit - grand_total`, **négatif** en cas de dépassement ; `is_over_budget` = `grand_total > budget_limit` (égalité sans dépassement) ; ces deux propriétés valent `None` sans `budget_limit`. Totaux calculés en Python sur les colonnes (piège « Somme de décimaux sous SQLite » de `CLAUDE.md`, aucun `Sum`), une seule requête pour les fournitures d'un projet ; montants comparés aussi en `str()` dans les tests.
* Libellés : `TO_BUY` « À acheter », `ORDERED` « Commandé », `RECEIVED` « Reçu », `TAKEN_FROM_STOCK` « Pris dans le stock ».
* `ProtectedError` / `IntegrityError` attendue dans un test : entourer de `transaction.atomic()` (piège de `CLAUDE.md`).

## Critères d'acceptation
* [ ] Valeurs par défaut, libellés, `__str__`, tri `["pk"]`, `CASCADE` depuis `Project`, `SET_NULL` de `task` et `inventory_item`.
* [ ] `quantity` `0` et négative, prix négatifs refusés par `full_clean()` (sous le champ, avec le bon message) et en base (`IntegrityError` par `objects.filter().update()`) ; prix vides et `0.00` acceptés, `quantity` `0.01` acceptée.
* [ ] `clean()` : tâche d'un autre projet refusée sous `task` ; tâche du projet et vide acceptées ; fourniture sans projet sans plantage.
* [ ] `create_supply()` : `project` déduit de `task`, `name` recopié de l'article d'inventaire (absent et `""`), valeurs données conservées, `project` contradictoire refusé, rien d'écrit si invalide (vérifié par `SupplyItem.objects.exists()`).
* [ ] `effective_unit_price`, `line_total` (arrondi `ROUND_HALF_UP` au centime, `0.00` sans prix) et totaux par statut ; budget restant positif, nul et négatif, dépassement, égalité sans dépassement, projet sans budget (`None`) ; projet sans fourniture → `0.00` partout ; fournitures d'un autre projet ignorées.
* [ ] Migration `0004` générée ; `makemigrations --check --dry-run` sans changement.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
