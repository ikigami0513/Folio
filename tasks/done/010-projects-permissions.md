# Ticket 010 — App `projects` : permissions par rôle et matrice testée

- **Référence** : `docs/ROADMAP.md` ticket 010 / `docs/ARCHITECTURE_MASTER.md` sections 8.2 (matrice des permissions, combinaison avec les permissions Django) et 8.4 (tests)
- **Mode recommandé** : `Autonome` *(choix de cloisonnement tranché le 2026-12-12 : section 8.2)*
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Le ticket 009 a créé `projects` avec `ProjectCategory`, `Project`, `ProjectMembership` (rôles `OWNER` / `EDITOR` / `VIEWER`, `UniqueConstraint` projet + utilisateur) et `services/projects.py` (`create_project`, `change_member_role`, `remove_member`, dernier `OWNER` protégé, sans contrôle de droits). Aucun admin n'existe encore. Ce ticket écrit les fonctions de droits **par projet** que l'admin (ticket 015) combinera avec les permissions Django du modèle.

## Objectif
Créer `projects/permissions.py` : `get_role`, `get_accessible_projects`, `get_editable_projects`, `can_view_project`, `can_edit_project`, `can_manage_members`, `can_delete_project`, et tester la matrice complète `OWNER` / `EDITOR` / `VIEWER` / non-membre / superuser / inactif / anonyme. Lecture seule : aucune écriture en base. Corriger aussi la garde d'imports de `projects/tests/test_models.py`.

## Périmètre autorisé
* **À créer / modifier :**
  * `projects/permissions.py`
  * `projects/tests/test_permissions.py` (fabriques de `projects/tests/factories.py` réutilisées, complétées au besoin)
  * `projects/tests/test_models.py` : `DependencyGraphTests` seulement (voir « Contraintes clés »)
  * `docs/ROADMAP.md` (cocher 010), `CLAUDE.md` (« Carte du code » : nouvelle ligne `projects/permissions.py`, ligne `projects/tests/` complétée)
* **Hors périmètre (ne PAS modifier) :**
  * Modèles et migrations de `projects` ; `services/projects.py` (les services restent sans contrôle de droits)
  * Points ouverts n° 1 et 2 de `docs/ARCHITECTURE_MASTER.md` section 10 (`ProjectMembership.user` en `CASCADE`, `budget_limit` négatif) : ticket 011
  * Admin, menu, dashboard (tickets 015, 018) ; `Task` et modèles suivants (011 à 013)
  * `accounts`, `documents`, `budget`, `inventory`, `config/`

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, aucune donnée personnelle en seed).
* **Rôles seulement** : `permissions.py` ne lit **ni** les permissions Django du modèle (`projects.view_project`…) **ni** `is_staff`. L'admin du ticket 015 combinera « permission Django **et** rôle » (section 8.2) ; l'entrée de l'admin (`admin_view`) contrôle déjà `is_staff`. Dire ce partage dans la docstring du module.
* **Ordre des contrôles**, identique dans toutes les fonctions : utilisateur inactif (dont `AnonymousUser`, dont `is_active` vaut `False`) → aucun accès, **sans requête** ; puis superuser → accès complet, sans requête ; puis rôle lu en base. Un superuser inactif n'a aucun accès.
* `get_role(user, project) -> str | None` : rôle stocké de l'adhésion (`ProjectRole`), `None` pour un non-membre ou un utilisateur inactif ; ignore le statut de superuser (rôle réel). Lu en base à chaque appel, une requête au plus, jamais mis en cache sur l'instance.
* `can_view_project` (tout rôle), `can_edit_project` (`OWNER` ou `EDITOR`), `can_manage_members` et `can_delete_project` (`OWNER` seul) : `bool`, bâties sur `get_role` après les contrôles inactif / superuser. `can_delete_project` reste une fonction distincte même si sa règle égale aujourd'hui celle de `can_manage_members`.
* `get_accessible_projects(user)` / `get_editable_projects(user)` : `QuerySet` de `Project`, paresseux, utilisables dans `get_queryset()` et `formfield_for_foreignkey()` ; inactif → `Project.objects.none()`, superuser → `Project.objects.all()`.
  * Pas de `.distinct()` : la contrainte d'unicité projet + utilisateur garantit au plus une ligne par projet.
  * Dans `get_editable_projects`, l'utilisateur et le rôle sont filtrés dans **un seul** `filter(memberships__user=user, memberships__role__in=[...])` : deux `filter()` chaînés sur une relation multiple font deux jointures indépendantes et retiendraient un projet où l'utilisateur est `VIEWER` parce qu'un autre membre y est `EDITOR`.
* **Garde d'imports** (`DependencyGraphTests`) : remplacer la recherche de sous-chaîne par l'expression régulière multiligne `^\s*(from|import)\s+(budget|inventory)\b` (`re.MULTILINE`) ; une docstring comme « copied from inventory_item.name » (ticket 013) ne doit plus la déclencher. Ajouter un test qui le vérifie sur une chaîne d'exemple. Le ticket 014 retirera `inventory` de l'expression.

## Critères d'acceptation
* [ ] Matrice testée pour chaque fonction et chaque cas (`OWNER`, `EDITOR`, `VIEWER`, non-membre, superuser non membre, membre `OWNER` inactif, `AnonymousUser`), sur deux projets distincts : aucune fuite d'un projet à l'autre.
* [ ] Piège des jointures couvert : un utilisateur `VIEWER` d'un projet dont un autre membre est `EDITOR` n'obtient pas ce projet par `get_editable_projects`.
* [ ] `get_role` renvoie le rôle relu en base après un `change_member_role` (instance d'adhésion ou de projet déjà chargée).
* [ ] Nombre de requêtes : une seule à l'évaluation des deux `QuerySet`, quel que soit le nombre de projets (`assertNumQueries` avec 1 puis 3 projets) ; `can_*` en une requête au plus, aucune pour un superuser ou un inactif.
* [ ] La garde d'imports passe sur le code actuel et ignore une mention en docstring.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
