# Ticket 005 — App `inventory` : mouvements de stock dans l'admin

- **Référence** : `docs/ROADMAP.md` ticket 005 / `docs/ARCHITECTURE_MASTER.md` sections 7.2 (`stock.py`) et 7.3
- **Mode recommandé** : `Autonome` (gros ticket : lancer avec `--max-turns 100 --timeout 3600`)
- **Durée de revue cible** : 15 minutes

## Contexte & Relais
Le ticket 004 a créé l'admin du catalogue (`inventory/admin.py`) : la quantité d'un article se saisit à l'ajout, puis reste en lecture seule. Le service `adjust_stock()` (002) sait la changer, mais aucune page ne l'appelle encore et l'historique n'est visible nulle part.

## Objectif
1. Changer le stock d'un article d'une quantité libre, par une page « Ajuster le stock ».
2. Ajouter ou retirer une unité depuis la liste des articles.
3. Consulter l'historique des mouvements, sur la fiche d'un article et dans une liste dédiée.

## Périmètre autorisé
* **À créer / modifier :**
  * `inventory/services/stock.py` : **ajout** de `set_stock()` seulement, `adjust_stock()` et `create_item()` inchangés
  * `inventory/forms.py` (nouveau), `inventory/admin.py`
  * `inventory/templates/admin/inventory/inventoryitem/adjust_stock.html` (nouveau)
  * `inventory/tests/test_stock.py` (`set_stock`), `inventory/tests/test_admin.py` (menu, liste), `inventory/tests/test_admin_stock.py` (nouveau)
  * `config/navigation.py` (entrée « Mouvements de stock »)
  * `docs/ROADMAP.md` (cocher 005), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * `inventory/models.py`, les migrations, les autres fichiers d'`inventory/services/`
  * Ajustement de plusieurs articles à la fois par une quantité libre, transfert entre inventaires
  * Tableau de bord (006, 007), `accounts`, `documents`, `budget`, dépendances Poetry

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, précision numérique, aucune donnée personnelle en seed).

### Page « Ajuster le stock »
* **Modèle à suivre** : la page « Joindre un justificatif » de `TransactionAdmin` (`get_urls()` en tête, `attach_document_view`, gabarit `attach_document.html`).
* URL `<id>/adjust-stock/`, nom `admin:inventory_inventoryitem_adjust_stock` ; 403 sans `has_change_permission`, 404 si l'article n'existe pas. Lien « Ajuster le stock » dans une colonne de la liste et sur la fiche, seulement pour qui a le droit de modifier ; absent de la page d'ajout.
* La page affiche l'article, son emplacement (`full_location`) et sa quantité actuelle avec l'unité.
* **`StockAdjustmentForm`** (`forms.Form`, widgets Unfold explicites) :
  * `operation`, trois choix : « Entrée (réapprovisionnement) », « Sortie (consommation) », « Comptage (quantité réelle en stock) » ;
  * `quantity` : `DecimalField` (10 chiffres, 2 décimales), jamais négative ; strictement positive pour une entrée ou une sortie, `0` accepté pour un comptage (erreur sous le champ) ;
  * `reference_note` : facultative, 255 caractères au plus.
* L'utilisateur ne tape jamais de signe. Entrée → `adjust_stock(+quantity, RESTOCK)` ; sortie → `adjust_stock(-quantity, CONSUMED)` ; comptage → `set_stock(quantity)`. `performed_by=request.user` dans tous les cas.
* **`set_stock(item_id, quantity, performed_by=None, reference_note="") -> StockMovement`** : dans un `atomic()`, relit l'article en base, calcule l'écart et appelle `adjust_stock(..., ADJUSTMENT)`. Le calcul ne se fait pas dans la vue, où la quantité affichée peut être périmée. Quantité comptée égale au stock → `ValidationError` « La quantité comptée est déjà celle du stock. » ; quantité négative → `ValidationError` ; article inconnu → `ITEM_NOT_FOUND_MESSAGE`.
* Erreur d'un service : `form.add_error(None, error.messages)`, jamais l'exception entière (elle peut nommer un champ absent du formulaire). Succès : message donnant l'article et sa nouvelle quantité, puis retour à la fiche de l'article.
* Un article inactif peut être ajusté (vider un bac retiré).

### Actions de la liste
* « Retirer 1 unité (Consommé) » (`CONSUMED`) et « Ajouter 1 unité (Réappro) » (`RESTOCK`), réservées à `inventory.change_inventoryitem` (`permissions=["change"]`) : `adjust_stock(..., performed_by=request.user)` article par article. Un refus (`ValidationError`, stock insuffisant compris) devient un message d'erreur sans bloquer les autres articles ; un message de succès compte les articles modifiés.

### Historique
* **`StockMovementInline`** (`unfold.admin.TabularInline`) sur la page de modification seulement : aucun ajout, modification ni suppression.
* **`StockMovementAdmin`** : ajout, modification et suppression refusés ; colonnes date, article, variation signée, quantité après, motif, auteur, note ; filtres motif et inventaire ; recherche sur le nom et la référence de l'article ; `list_select_related`.

## Points d'attention
* **Suppression d'un article qui a bougé** : une fois `StockMovement` enregistré dans l'admin avec une suppression interdite, la page doit toujours afficher le refus `PROTECT` (tests de `ItemDeleteTests`).
* **Menu** : `test_entries_shown_with_permissions` compare la liste exacte des entrées ; l'adapter.

## Critères d'acceptation
* [ ] Page « Ajuster le stock » : entrée de 100, sortie de 2,50 et comptage donnent la bonne quantité, un seul mouvement au bon motif, au nom de l'utilisateur, avec la note.
* [ ] Comptage à 0 : stock vidé ; comptage supérieur ou inférieur au stock : écart exact ; comptage égal au stock : refus expliqué, aucun mouvement.
* [ ] Refus, rien n'est écrit : sortie supérieure au stock (message du service), quantité nulle en entrée ou en sortie, négative, à trois décimales, opération inconnue ; résultat dépassant `max_digits` : message, jamais une erreur 500.
* [ ] `set_stock` : un article modifié entre-temps ne fausse pas le résultat (écart calculé sur la quantité en base).
* [ ] GET et POST de la page : 403 sans `change_inventoryitem` ; lien caché dans ce cas ; 404 pour un article inconnu.
* [ ] Chaque action de la liste change la quantité de 1 et crée un mouvement au bon motif, au nom de l'utilisateur.
* [ ] Sélection d'un article en stock et d'un article à 0 : « Retirer » modifie le premier, signale le second, et n'écrit rien pour lui.
* [ ] Actions absentes du menu et sans effet pour un utilisateur sans `change_inventoryitem`.
* [ ] Fiche d'un article : mouvements affichés, du plus récent au plus ancien ; aucune saisie possible ; absents de la page d'ajout.
* [ ] Liste et détail des mouvements : 200 ; page d'ajout, POST de modification et suppression : 403.
* [ ] Le nombre de requêtes de la liste des mouvements ne dépend pas de leur nombre.
* [ ] Entrée de menu visible avec la permission, cachée sans elle.
* [ ] Aucune migration nouvelle.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
