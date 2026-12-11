# Ticket 006 — App `inventory` : données du tableau de bord

- **Référence** : `docs/ROADMAP.md` ticket 006 / `docs/ARCHITECTURE_MASTER.md` sections 7.2 (`dashboard.py`) et 7.3 (« Section Dashboard Inventaire »)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Les tickets 001 à 005 ont livré le catalogue, les mouvements de stock, la recherche (`search_inventory()`) et toutes les pages de l'admin. Le tableau de bord `/admin/` n'affiche encore que les Finances ; le ticket 007 y ajoutera les onglets et le gabarit.

## Objectif
Écrire `get_inventory_dashboard_context(request)`, qui calcule tous les chiffres de la future section Inventaire, sans gabarit et sans la brancher.

## Périmètre autorisé
* **À créer / modifier :**
  * `inventory/services/dashboard.py` (nouveau)
  * `inventory/tests/test_dashboard.py` (nouveau)
  * `docs/ROADMAP.md` (cocher 006), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * `config/dashboard.py`, gabarits, onglets et sélecteur visible (007)
  * Modèles, migrations, admin et autres services d'`inventory` ; les autres apps ; dépendances Poetry

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, précision numérique, aucune donnée personnelle en seed).
* **Modèle à suivre** : `budget/dashboard.py` (dataclass figée, `{}` sans permission). Emplacement `inventory/services/dashboard.py`, celui de l'architecture.
* Renvoie `{"inventory_dashboard": InventoryDashboard(...)}`, ou `{}` sans la permission `inventory.view_inventoryitem`.
* **`?inventory=all|<slug>`** : absent, vide ou `all` → tous les inventaires actifs ; slug inconnu ou inactif → tous, avec `invalid_inventory=True`. L'inventaire choisi (`None` = tous) et la liste des inventaires actifs font partie du résultat.
* **Articles comptés** : ceux de `search_inventory()` (articles actifs des inventaires actifs), jamais une règle réécrite. Chiffres limités à l'inventaire choisi :
  * références en stock (`quantity > 0`) ; alertes de stock bas ; articles de récupération (`SALVAGED`, quantité nulle comprise) ; mouvements des 7 derniers jours (`created_at` depuis maintenant moins 7 jours) ;
  * répartition : une ligne par inventaire actif (ou le seul choisi), y compris un inventaire vide : références, en stock, stock bas ;
  * articles en stock bas, dans l'ordre de `search_inventory()` ;
  * 15 derniers mouvements, du plus récent au plus ancien.
* **Mouvements** : ceux d'un article désactivé comptent toujours (l'historique reste vrai) ; ceux d'un inventaire inactif ne comptent pas. Sans `inventory.view_stockmovement` : `can_view_movements=False`, compteur `None`, liste vide et aucune requête sur les mouvements.

## Critères d'acceptation
* [ ] Base vide : zéros et listes vides, aucune erreur.
* [ ] Chaque chiffre est exact sur un jeu mêlant deux inventaires, un inventaire inactif, un article inactif, un article à 0 et un article sous son seuil.
* [ ] `?inventory=<slug>` limite tous les chiffres ; slug inconnu ou inactif : tous les inventaires et `invalid_inventory=True`.
* [ ] Un mouvement vieux de plus de 7 jours n'entre pas dans le compteur mais reste dans la liste ; la liste s'arrête à 15.
* [ ] Sans `view_inventoryitem` : `{}`. Sans `view_stockmovement` : aucun mouvement, le reste inchangé.
* [ ] Le nombre de requêtes ne dépend ni du nombre d'articles, ni d'inventaires, ni de mouvements, lecture de l'article, de son inventaire et de l'auteur de chaque mouvement comprise.
* [ ] Aucune migration nouvelle.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
