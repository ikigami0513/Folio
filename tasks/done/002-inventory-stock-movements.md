# Ticket 002 — App `inventory` : mouvements de stock

- **Référence** : `docs/ROADMAP.md` ticket 002 / `docs/ARCHITECTURE_MASTER.md` sections 3, 7.1 (`StockMovement`) et 7.2 (`stock.py`)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Le ticket 001 a créé l'app `inventory` : `Inventory`, `ItemCategory`, `InventoryItem` (quantité `>= 0` par contrainte `CHECK`, `bin_code` normalisé dans `save()`) et la fabrique `make_item`. `quantity` y est un simple champ, sans historique.

## Objectif
Ajouter le modèle `StockMovement`, le champ `InventoryItem.is_active` et le service `stock.py`, seul chemin pour changer une quantité : chaque entrée ou sortie laisse une trace. Aucune interface.

## Périmètre autorisé
* **À créer / modifier :**
  * `inventory/models.py` (`MovementReason`, `StockMovement`, `InventoryItem.is_active`), `inventory/migrations/0002_*.py`
  * `inventory/services/stock.py`
  * `inventory/tests/test_stock.py`
  * `docs/ROADMAP.md` (cocher 002), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * Recherche (003), admin et menu (004, 005), tableau de bord (006)
  * Bloquer l'écriture directe de `quantity` dans le modèle (l'admin la mettra en lecture seule au ticket 004)
  * `accounts`, `documents`, `budget`, dépendances Poetry

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, précision numérique, aucune donnée personnelle en seed).
* **`InsufficientStockError`** hérite de `ValidationError`, message en français.
* **`StockMovement.item`** en `PROTECT` : un article qui a bougé ne se supprime plus. **`InventoryItem.is_active`** (`BooleanField`, « actif », vrai par défaut) servira à le masquer ; ce ticket n'ajoute que le champ, aucun filtrage.
* **`adjust_stock(item_id, delta, reason, performed_by=None, reference_note="")`** : dans `transaction.atomic()`, article **relu en base** avec `select_for_update()` (sans effet sous SQLite, où le verrou vient de `transaction_mode = "IMMEDIATE"`). Enregistrer l'article avec `update_fields=["quantity", "updated_at"]` (sans `updated_at`, la date de modification ne serait pas écrite).
* **`create_item(*, quantity=Decimal("0.00"), performed_by=None, **fields)`** : `full_clean()`, article créé à quantité nulle, puis `adjust_stock(reason=INITIAL)` si `quantity > 0` ; le tout dans un seul `atomic()`. Pas de signal `post_save` : les fabriques de tests créent des articles sans mouvement.
* `StockMovement` passe par `full_clean()` avant l'enregistrement : un `delta` à trois décimales ou hors de `max_digits` est refusé (SQLite ne le contrôle pas).
* Contrainte `CHECK` : `delta != 0`. Motifs en français ; `performed_by` par `settings.AUTH_USER_MODEL`, `SET_NULL`.
* Messages d'erreur en constantes `*_MESSAGE`.

## Critères d'acceptation
* [ ] `StockMovement` a les champs de la section 7.1 (`item` en `PROTECT`), tri du plus récent au plus ancien (`-created_at`, `-id`).
* [ ] Entrée et sortie : quantité mise à jour, `quantity_after` exact, `updated_at` de l'article avancé ; sortir **tout** le stock est accepté.
* [ ] Sortie supérieure au stock : `InsufficientStockError`, quantité inchangée, aucun mouvement.
* [ ] `delta` nul (service et base), à trois décimales, ou motif inconnu : refusé, rien n'est écrit.
* [ ] Un article périmé en mémoire ne fausse pas le calcul (deux `adjust_stock` successifs sur le même identifiant).
* [ ] `create_item` : quantité 5 → un mouvement `INITIAL` de 5 ; quantité 0 → aucun mouvement ; quantité négative ou code de bac invalide → refus, aucun article.
* [ ] Supprimer l'utilisateur garde le mouvement (`performed_by` vide) ; supprimer un article qui a bougé est refusé (`ProtectedError`), un article sans mouvement se supprime.
* [ ] `InventoryItem.is_active` vaut vrai par défaut.
* [ ] Une seule migration nouvelle, `0002`.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
