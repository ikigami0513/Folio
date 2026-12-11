# Ticket 004 — App `inventory` : admin du catalogue

- **Référence** : `docs/ROADMAP.md` ticket 004 / `docs/ARCHITECTURE_MASTER.md` sections 7.3 et 9 (menu)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Les tickets 001 à 003 ont créé les modèles d'`inventory`, le service `stock.py` (`create_item`, `adjust_stock`) et `search_inventory()`. Aucune page d'admin n'existe encore pour cette app.

## Objectif
Rendre le catalogue utilisable dans l'admin Unfold : inventaires, catégories et articles, avec leur groupe dans le menu latéral. La quantité ne s'y modifie jamais directement.

## Périmètre autorisé
* **À créer / modifier :**
  * `inventory/admin.py`
  * `inventory/tests/test_admin.py`
  * `config/navigation.py` (groupe « Inventaire & Stock ») et le test des groupes du menu dans `budget/tests/test_admin_internal_transfers.py` (`SidebarTransferEntryTests`), seulement s'il échoue
  * `docs/ROADMAP.md` (cocher 004), `docs/ARCHITECTURE_MASTER.md` section 9 (groupe 4 en place), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * `inventory/models.py`, les migrations, `inventory/services/`
  * Actions « Retirer / Ajouter 1 unité », mouvements en ligne, `StockMovementAdmin` et son entrée de menu (005)
  * Tableau de bord (006, 007), `accounts`, `documents`, `budget` (sauf le test ci-dessus), dépendances Poetry

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, précision numérique, aucune donnée personnelle en seed).
* **Quantité** : saisie à la création, en lecture seule ensuite (`get_readonly_fields`). À la création, `save_model` appelle `create_item(quantity=..., performed_by=request.user, ...)`, puis recopie la ligne créée dans `obj` (même technique que `TransactionAdmin.save_model`), pour que les documents, l'historique et la redirection visent le bon article. Ne jamais passer `documents` à `create_item` (`TypeError` : M2M) : c'est `save_related` qui les rattache, sur l'article recopié.
* **`InventoryItemAdmin`** : colonnes inventaire, code de bac (badge), nom, référence, catégorie, quantité avec unité, état, badge « Stock bas », actif ; `list_select_related` ; recherche sur `name`, `reference`, `bin_code`, `specs`, `inventory__name` ; filtres inventaire, catégorie, état, actif et stock bas ; `documents` en autocomplétion.
* **Filtre « Stock bas »** : même règle que `InventoryItem.is_low_stock`, en base. Il garde les articles inactifs (le filtre « actif » sert à les écarter) : ne pas passer par `search_inventory()`, qui les exclut.
* `InventoryAdmin` et `ItemCategoryAdmin` : slug pré-rempli, recherche, filtre « actif ».
* **Menu** : groupe entre « Coffre documentaire » et « Administration », entrées Articles, Inventaires, Catégories d'articles, par `_model_entry`.

## Point d'attention
Un article qui a bougé ne se supprime pas (`PROTECT`) : l'admin doit afficher sa page de refus, jamais une erreur 500.

## Critères d'acceptation
* [ ] Les pages liste, ajout et modification des trois modèles répondent 200.
* [ ] Ajout d'un article avec quantité 5 : quantité 5, un mouvement `INITIAL` de 5 au nom de l'utilisateur ; avec quantité 0 : aucun mouvement. Les documents choisis sont rattachés.
* [ ] Ajout refusé, rien n'est écrit : code de bac invalide (erreur sous le champ), quantité négative (erreur en haut du formulaire, car elle vient de la contrainte `CHECK`).
* [ ] Ajout avec une photo : fichier enregistré sous `inventory/<slug>/` (test en `TemporaryMediaTestCase`).
* [ ] Modification : un POST contenant une autre quantité la laisse inchangée et ne crée aucun mouvement.
* [ ] Recherche, filtre « Stock bas » (seuil nul et égalité compris) et badge vérifiés.
* [ ] Le nombre de requêtes de la liste ne dépend pas du nombre d'articles.
* [ ] Suppression d'un article qui a bougé refusée proprement.
* [ ] Menu : groupe visible avec les permissions, entrées cachées sans elles ; « Inventaires » inactive sur la page des articles.
* [ ] Aucune migration nouvelle.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
