# Ticket 001 — App `inventory` : modèles du catalogue et codes de bac

- **Référence** : `docs/ROADMAP.md` ticket 001 / `docs/ARCHITECTURE_MASTER.md` sections 3, 7.1 et 7.2 (`locations.py`)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
La V1 (`accounts`, `documents`, `budget`) est sur `master`, et aucune app `inventory` n'existe. Ce ticket suppose le ticket 000 terminé : `pytest` et Pillow (exigé par `ImageField`) sont installés. Si Pillow manque, s'arrêter et le signaler, sans remplacer le champ.

## Objectif
Créer l'app `inventory` avec les trois modèles du catalogue (`Inventory`, `ItemCategory`, `InventoryItem`) et la fonction qui normalise les codes de bac (`A-4-2`). Aucune interface.

## Périmètre autorisé
* **À créer / modifier :**
  * `inventory/` : `__init__.py`, `apps.py` (nom affiché « Inventaire & Stock »), `models.py`, `migrations/`
  * `inventory/services/` : `__init__.py` (vide), `locations.py`
  * `inventory/tests/` : `__init__.py`, `factories.py`, `test_locations.py`, `test_models.py`
  * `config/settings.py` : `"inventory"` à la fin de `INSTALLED_APPS`, rien d'autre
  * `docs/ROADMAP.md` (cocher 001) et `CLAUDE.md` (« Carte du code » seulement : nouvelles lignes)
* **Hors périmètre (ne PAS modifier) :**
  * `StockMovement`, `adjust_stock()` et le mouvement `INITIAL` (ticket 002) : ici, `quantity` est un simple champ
  * Recherche (003), admin et menu (004), tableau de bord (006)
  * `accounts`, `documents`, `budget`, dépendances Poetry

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, précision numérique, aucune donnée personnelle en seed).
* **Dépendances** : `inventory` n'importe ni `budget` ni `projects` ; `InventoryItem.documents` vise `"documents.Document"` par son nom.
* **`normalize_bin_code(raw_code)`** : `strip()` puis `upper()`, puis regex `[A-Z0-9]+(-[A-Z0-9]+){1,3}` sur toute la chaîne (`fullmatch` ou `\Z`, jamais `$`). Une espace **intérieure** est refusée, pas supprimée : `A 4-2` deviendrait `A4-2`, un autre bac. Refus : `ValidationError` en français, message en constante `*_MESSAGE`. `locations.py` n'importe aucun modèle.
* `InventoryItem.clean()` et `save()` normalisent tous deux `bin_code` (dans `clean()`, l'erreur est portée par le champ `bin_code`).
* **Contraintes `CHECK` en base** : `quantity >= 0` et `min_stock_alert >= 0`.
* **`item_photo_path`** : `inventory/<slug de l'inventaire>/<uuid8><ext>`, nom d'origine abandonné, extension en minuscules, sur le modèle de `document_upload_path`. `objects.create()` saute les validateurs : le slug passe par `validate_slug` avant de devenir un nom de dossier.

## Critères d'acceptation
* [ ] Les trois modèles ont les champs, valeurs par défaut, `on_delete` et `related_name` de la section 7.1 ; `verbose_name` et choix en français ; `__str__` = `name`.
* [ ] `normalize_bin_code` : `" a-4-2 "` → `A-4-2` ; `B-12` et `MUR1-E2-B4` acceptés ; refusés : vide, `A`, `A-`, `-A`, `A--2`, `A 4-2`, `A-4-2-1-5`, `É-1`, `A_1-2`, et `"A-4\nB"` (saut de ligne intérieur).
* [ ] `InventoryItem.objects.create(bin_code="a-4-2")` enregistre `A-4-2` ; un code invalide est refusé et rien n'est enregistré.
* [ ] `is_low_stock` : faux avec un seuil à `0`, même sans stock ; vrai si `quantity` est inférieure **ou égale** à un seuil positif ; faux au-dessus.
* [ ] `full_location` = `Atelier / A-4-2` ; `cabinet_code` = `A`.
* [ ] Quantité ou seuil négatif refusé par la base ; catégorie ou inventaire utilisé non supprimable (`PROTECT`).
* [ ] Photo : chemin conforme, extension `svg` refusée par `full_clean()`, slug `../x` refusé sans rien écrire sur le disque (`TemporaryMediaTestCase` de `documents/tests/base.py`).
* [ ] Une seule migration, `inventory/migrations/0001_initial.py`.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
