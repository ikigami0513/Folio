# Ticket 019 — App `projects` : onglet Projets du tableau de bord (gabarit et branchement)

- **Référence** : `docs/ROADMAP.md` ticket 019 / `docs/ARCHITECTURE_MASTER.md` sections 8.3 (« Section Dashboard Projets (4 blocs) ») et 9 (dashboard modulaire)
- **Mode recommandé** : `Interactif` (choix de présentation des cartes et des filtres)
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Le ticket 018 a livré `projects/services/dashboard.py` : `get_projects_dashboard_context(request)` → `{"projects_dashboard": ProjectsDashboard}` (cartes `active_projects`, `next_tasks`, `supplies_to_buy`, `waiting_tasks`, `filters` / `invalid_filters`, `can_view_*`), ou `{}` sans permission ; un bloc masqué vaut `None`, un bloc vide `()`. `config/dashboard.py` assemble déjà les onglets `finances` et `inventory`, et `templates/admin/index.html` inclut la partie de l'onglet actif.

## Objectif
Afficher l'onglet « Projets » du tableau de bord : ajout de la partie dans `dashboard_callback` (onglet `projects` après `inventory`) et gabarit `projects/templates/projects/dashboard.html` des quatre blocs, avec le formulaire GET des filtres « Que faire maintenant ? ».

## Périmètre autorisé
* **À créer / modifier :**
  * `config/dashboard.py` (onglet `projects` dans `TABS`, appel de `get_projects_dashboard_context`)
  * `templates/admin/index.html` (inclusion de `projects/dashboard.html` pour `active_tab == "projects"`)
  * `projects/templates/projects/dashboard.html` (nouveau)
  * `projects/tests/test_admin_dashboard.py` (nouveau)
  * `inventory/tests/test_admin_dashboard.py` (**tests seulement**) : `DashboardTabsTests` attend exactement `[("Finances", …), ("Inventaire", …)]` pour le superuser et `{period, inventory, tab}` dans les liens d'onglet ; y ajouter l'onglet « Projets », sinon ces tests cassent
  * `projects/formatting.py` (nouveau, si choisi en séance) : `format_euros` déplacé depuis `projects/admin.py`, qui l'importe (une ligne d'import modifiée dans `admin.py`), pour le partager avec un filtre de gabarit sans importer le module d'admin
  * `docs/ROADMAP.md` (cocher 019), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * `projects/services/dashboard.py` (sauf correction d'un défaut constaté, signalée en revue), modèles, migrations, `admin.py` (hors import de `format_euros`), code des apps `budget` et `inventory` (hors le test nommé plus haut)

## Contraintes clés
* Aucun JavaScript ; classes CSS limitées à celles du CSS précompilé d'Unfold (vérifiées par `grep` dans `styles.css`).
* Formulaire GET des filtres : champ caché `tab=projects`, `<select>` `duration` et `energy` (« Toutes » + choix des `TextChoices`), case `mine=1` ; valeurs courantes présélectionnées ; mention des filtres refusés (`invalid_filters`).
* Un bloc à `None` n'est pas rendu du tout ; un bloc vide affiche une mention « Rien à … ». Sur une carte, chaque chiffre à `None` est omis (progression, dernière séance, alerte budget, nombre à acheter).
* Liens vers les fiches de l'admin (projet, tâche, fourniture) ; montants affichés sans importer `budget` : choix à trancher en séance entre importer `format_euros` de `projects/admin.py` dans un filtre de `projects/templatetags/` ou le déplacer dans `projects/formatting.py` (recommandé).

## Critères d'acceptation
* [ ] Onglet « Projets » présent avec `view_project` ou `change_project`, absent sinon ; `?tab=projects` rend la seule partie Projets ; liens d'onglet gardant `duration` / `energy` / `mine`.
* [ ] Les quatre blocs rendus avec leurs données ; blocs masqués absents sans la permission correspondante.
* [ ] Filtres appliqués depuis le formulaire, valeur inconnue signalée ; un non-membre ne voit le nom d'aucun projet.
* [ ] Nombre de requêtes constant de la page `/admin/?tab=projects` (1 et 3 projets).
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
