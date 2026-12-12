# Ticket 014 — App `projects` : `consume_supply_from_inventory()`, pont atomique vers le stock

- **Référence** : `docs/ROADMAP.md` ticket 014 / `docs/ARCHITECTURE_MASTER.md` sections 3 (graphe : `projects` → `inventory` par `services/`), 8.2 (« Fournitures, budget & pont inventaire (`supplies.py`) ») et journal (section 11, entrée du 2026-12-12 sur `TAKEN_FROM_STOCK` réservé)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Le ticket 013 a créé `SupplyItem` (`inventory_item` en `ForeignKey("inventory.InventoryItem")`, `SET_NULL`, statut `TAKEN_FROM_STOCK`) et `projects/services/supplies.py` (`create_supply`, `line_total`, `project_supply_totals`). `inventory/services/stock.py` expose `adjust_stock(item_id, delta, reason, performed_by=None, reference_note="")` (relit l'article dans l'`atomic()`, lève `InsufficientStockError`, sous-classe de `ValidationError`) ; `MovementReason.PROJECT_USE` existe. Aucun module de `projects` n'importe encore `inventory` (garde `DependencyGraphTests` de `projects/tests/test_models.py`).

## Objectif
Ajouter à `projects/services/supplies.py` `consume_supply_from_inventory(supply_item_id, user) -> SupplyItem`, qui prélève la quantité de la fourniture dans le stock de son article par `adjust_stock()` et passe la fourniture en `TAKEN_FROM_STOCK`, le tout dans une seule transaction. `create_supply()` refuse désormais le statut `TAKEN_FROM_STOCK`, réservé à ce prélèvement.

## Périmètre autorisé
* **À créer / modifier :**
  * `projects/services/supplies.py` : `consume_supply_from_inventory`, constantes `SUPPLY_NOT_FOUND_MESSAGE`, `SUPPLY_WITHOUT_ITEM_MESSAGE`, `SUPPLY_ALREADY_TAKEN_MESSAGE`, `TAKEN_FROM_STOCK_RESERVED_MESSAGE` ; refus de `status = TAKEN_FROM_STOCK` dans `create_supply` ; premier import de `inventory.services.stock` (et de `inventory.models.MovementReason`)
  * `projects/tests/test_models.py` : retirer `inventory` du motif `FORBIDDEN_IMPORT` (`budget` reste interdit) et mettre à jour la docstring et `test_pattern_ignores_mentions_but_catches_imports`
  * `projects/tests/test_supplies.py` ; `projects/tests/factories.py` (`make_inventory_item` peut alors passer par `inventory.tests.factories` ou `inventory.services.stock.create_item` pour avoir un stock cohérent avec ses mouvements)
  * `docs/ROADMAP.md` (cocher 014), `CLAUDE.md` (« Carte du code » : lignes `projects/...`)
* **Hors périmètre (ne PAS modifier) :**
  * `inventory/` (aucune modification : on n'appelle que `adjust_stock`)
  * admin, menu, dashboard (le verrouillage de `status` dans l'admin est au ticket 017) ; `SupplyItem` et sa migration ; le reste de `create_supply` (déductions de `project` et `name`) et les calculs de prix

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe : `projects` appelle `inventory.services`, n'écrit jamais `InventoryItem` ni `StockMovement` lui-même ; jamais `budget` ; messages en français en constantes `*_MESSAGE` ; `Decimal` partout).
* Dans un `transaction.atomic()` : fourniture **relue en base par son identifiant** (instance périmée sans effet ; absente → `ValidationError(SUPPLY_NOT_FOUND_MESSAGE)`) ; `inventory_item_id` nul → `ValidationError(SUPPLY_WITHOUT_ITEM_MESSAGE)` ; statut déjà `TAKEN_FROM_STOCK` → `ValidationError(SUPPLY_ALREADY_TAKEN_MESSAGE)` ; puis `adjust_stock(item_id=supply.inventory_item_id, delta=-supply.quantity, reason=MovementReason.PROJECT_USE, performed_by=user, reference_note=f"Projet : {supply.project.name}")`, puis `status = TAKEN_FROM_STOCK` et `save(update_fields=["status", "updated_at"])`.
* `InsufficientStockError` remonte telle quelle ; rien n'est écrit (ni mouvement, ni statut) en cas d'erreur.
* Aucun contrôle de droits (l'admin du ticket 017 combine permission Django et `can_edit_project`).
* Article inactif (`is_active=False`) : prélèvement accepté, aucun contrôle ajouté (`adjust_stock` ne le contrôle pas, le stock existe physiquement).
* **`create_supply()`** : `status` égal à `TAKEN_FROM_STOCK` → `ValidationError({"status": TAKEN_FROM_STOCK_RESERVED_MESSAGE})` avant toute écriture (message : « Le statut « Pris dans le stock » est posé par le prélèvement dans l'inventaire. »). Aucune règle dans le modèle : `consume_supply_from_inventory` enregistre ce statut par `save(update_fields=...)`. Le test existant `test_line_total_without_price` de `test_supplies.py` passe par `make_supply` (insertion directe) et reste valable.

## Critères d'acceptation
* [ ] Prélèvement réussi : quantité de l'article diminuée, un `StockMovement` `PROJECT_USE` avec `delta = -quantity`, `performed_by`, `reference_note` « Projet : <nom> », fourniture en `TAKEN_FROM_STOCK` (relue en base).
* [ ] Quantité décimale (`0.50`) prélevée exactement ; stock amené exactement à `0` accepté.
* [ ] Stock insuffisant → `InsufficientStockError`, stock, mouvements et statut inchangés.
* [ ] Fourniture sans article, déjà prélevée, ou identifiant inconnu → `ValidationError` avec le bon message, rien d'écrit.
* [ ] Instance périmée (statut changé en base entre-temps) : le contrôle porte sur la base.
* [ ] Garde d'imports : `inventory` autorisé, `budget` toujours refusé.
* [ ] Article inactif prélevé normalement.
* [ ] `create_supply(status=SupplyStatus.TAKEN_FROM_STOCK, ...)` refusé sous `status` avec `TAKEN_FROM_STOCK_RESERVED_MESSAGE`, rien d'écrit ; les trois autres statuts acceptés.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
