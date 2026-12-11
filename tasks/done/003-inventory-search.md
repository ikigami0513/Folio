# Ticket 003 — App `inventory` : recherche d'articles

- **Référence** : `docs/ROADMAP.md` ticket 003 / `docs/ARCHITECTURE_MASTER.md` section 7.2 (`queries.py`)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Les tickets 001 et 002 ont créé le catalogue (`Inventory`, `ItemCategory`, `InventoryItem`, dont `is_active`) et le service `stock.py`. Rien ne permet encore de chercher un article ; `InventoryItem.is_active` n'est filtré nulle part.

## Objectif
Ajouter `search_inventory()`, recherche en lecture seule dans tous les inventaires actifs ou dans un seul, que le tableau de bord et l'app `projects` pourront réutiliser. Aucune interface.

## Périmètre autorisé
* **À créer / modifier :**
  * `inventory/services/queries.py`
  * `inventory/tests/test_queries.py`
  * `docs/ROADMAP.md` (cocher 003), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * `inventory/models.py` et les migrations (aucun changement de modèle)
  * Admin et menu (004, 005), tableau de bord (006)
  * Recherche insensible aux accents, tri par pertinence, recherche plein texte
  * `accounts`, `documents`, `budget`, dépendances Poetry

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, précision numérique, aucune donnée personnelle en seed).
* **Signature** : `search_inventory(query="", inventory_slug="", category_slug="", bin_prefix="", condition="", in_stock_only=False, low_stock_only=False) -> QuerySet[InventoryItem]`. Un argument vide ne filtre pas ; les filtres se cumulent.
* **Toujours exclus** : les articles inactifs et ceux d'un inventaire inactif, même ciblé par son slug. Une catégorie inactive n'exclut rien.
* `query` : espaces de bord retirées, puis `icontains` sur `name`, `reference`, `bin_code` ou `specs`. `bin_prefix` : espaces de bord puis tirets finaux retirés, puis code de bac **égal** au préfixe **ou commençant par** `<préfixe>-`, sans tenir compte de la casse ; vide après nettoyage = pas de filtre (ne pas passer par `normalize_bin_code`, qui refuse un préfixe comme `A`).
* Slug ou état inconnu : résultat vide, jamais d'exception.
* Stock bas : même règle que `InventoryItem.is_low_stock`, en base (`F()`).
* `select_related("inventory", "category")` : parcourir le résultat ne relance pas de requête. Tri explicite et stable : `name`, `pk`.

## Point d'attention
Sous SQLite, `icontains` n'ignore la casse que pour les lettres sans accent : « écrou » ne trouve pas « Écrou ». Accepté dans ce ticket ; à signaler dans la docstring.

## Critères d'acceptation
* [ ] Sans argument : tous les articles actifs des inventaires actifs, triés.
* [ ] `query` trouve dans chacun des quatre champs, sans tenir compte de la casse (lettres sans accent) ; une requête d'espaces ne filtre pas.
* [ ] Inventaire, catégorie, état et préfixe de bac filtrent, seuls et combinés.
* [ ] Préfixe de bac par segments entiers : `a-4` et `A-4-` trouvent `A-4` et `A-4-2`, jamais `A-40-1` ; `A` trouve `A-4-2`, jamais `AB-1` ; `-` seul ne filtre pas.
* [ ] `in_stock_only` garde les quantités `> 0` ; `low_stock_only` donne exactement les articles dont `is_low_stock` est vrai (seuil nul et égalité compris).
* [ ] Article inactif ou inventaire inactif : jamais renvoyé ; slug inconnu : résultat vide.
* [ ] Une seule requête pour parcourir le résultat en lisant l'inventaire et la catégorie (`assertNumQueries`).
* [ ] Aucune migration nouvelle.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
