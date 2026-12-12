# Ticket 009 — App `projects` : modèles de base et propriétaire protégé

- **Référence** : `docs/ROADMAP.md` ticket 009 / `docs/ARCHITECTURE_MASTER.md` sections 3, 8.1 (`ProjectCategory`, `Project`, `ProjectMembership`), 8.2 (permissions hors de ce ticket) et 8.4 (tests)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
L'extension `inventory` est terminée (tickets 001 à 008) et aucune app `projects` n'existe. `projects` est au sommet du graphe (`accounts` → `documents` → `budget` / `inventory` → `projects`) : elle pourra importer `documents` et `inventory`, jamais l'inverse, et n'importe jamais `budget`. Ce ticket pose son socle, sans permission (ticket 010), admin, menu ni dashboard (tickets 015 et 018).

## Objectif
Créer l'app `projects` avec `ProjectCategory`, `Project` et `ProjectMembership` (section 8.1), leur migration, et les services qui garantissent qu'un projet existant a toujours au moins un `OWNER` : le créateur devient `OWNER` à la création, et le dernier `OWNER` ne peut être ni retiré ni rétrogradé. Aucune interface.

## Périmètre autorisé
* **À créer / modifier :**
  * `projects/` : `__init__.py`, `apps.py` (nom affiché « Projets & Chantiers »), `models.py`, `migrations/0001_initial.py`
  * `projects/services/` : `__init__.py` (vide), `projects.py`
  * `projects/tests/` : `__init__.py`, `factories.py`, `test_models.py`, `test_projects.py`
  * `config/settings.py` : `"projects"` à la fin de `INSTALLED_APPS` (après `inventory`), rien d'autre
  * `docs/ROADMAP.md` (cocher 009), `CLAUDE.md` (« Carte du code » seulement : nouvelles lignes)
* **Hors périmètre (ne PAS modifier) :**
  * `Task`, `SessionLog`, `ProjectDecision`, `SupplyItem`, `ExternalLink` (tickets 011 à 013) ; `permissions.py` (ticket 010) ; admin, menu, dashboard (015, 018)
  * `accounts`, `documents`, `budget`, `inventory` ; dépendances Poetry

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, précision numérique, aucune donnée personnelle en seed).
* **Modèles** : champs, valeurs par défaut, `on_delete` et `related_name` exactement ceux de la section 8.1 ; choix en `TextChoices` au niveau du module, nommés `ProjectStatus` et `ProjectRole` ; `budget_limit` en `DecimalField(max_digits=10, decimal_places=2)` ; utilisateur par `settings.AUTH_USER_MODEL` ; `Project.documents` vise `"documents.Document"` par son nom. Ce que la section 8.1 ne précise pas : `slug` saisi par l'appelant (aucune génération automatique), `description` en `TextField(blank=True)`, `created_at` / `joined_at` en `auto_now_add`, `updated_at` en `auto_now`. `verbose_name` et libellés des choix en français ; `__str__` = `name` (projet, catégorie) ; tri par `name`.
* **Services** (`services/projects.py`), en arguments nommés, dans `transaction.atomic()`, erreurs en `ValidationError` avec messages en constantes `*_MESSAGE` :
  * `create_project(*, created_by, **fields)` : projet validé par `full_clean()`, puis adhésion `OWNER` du créateur ; `documents` n'est pas accepté (rattaché ensuite par l'appelant).
  * `change_member_role(*, membership, role)` et `remove_member(*, membership)` : l'adhésion est **relue en base par sa clé** dans l'`atomic()` (l'instance reçue peut être périmée), puis le compte des `OWNER` du projet est relu en base au même endroit (piège « contrôle déjà existant » de `CLAUDE.md`). Refus si l'opération laisserait le projet sans `OWNER` ; promouvoir en `OWNER` ou garder `OWNER` est toujours accepté ; un rôle inconnu est refusé par `full_clean()`.
  * Aucun contrôle de droits dans ces services : qui peut gérer les membres relève de `permissions.py` (ticket 010).
* La suppression d'un `Project` (`CASCADE` vers ses adhésions) reste possible : la protection ne vaut que pour un projet qui continue d'exister.
* **À signaler dans le résumé final, sans le trancher ni modifier quoi que ce soit** :
  * `ProjectMembership.user` en `CASCADE` (section 8.1) : supprimer un utilisateur qui est le dernier `OWNER` d'un projet laisse ce projet sans propriétaire.
  * La protection du dernier `OWNER` ne vit que dans les services : un inline d'admin (ticket 015) qui enregistrerait les adhésions directement la contournerait.
  * `budget_limit` accepte une valeur négative (la section 8.1 ne l'interdit pas).

## Critères d'acceptation
* [ ] Les trois modèles et `UniqueConstraint(fields=["project", "user"])` existent ; une seule migration, `projects/migrations/0001_initial.py` ; `makemigrations --check --dry-run` ne détecte rien.
* [ ] Valeurs par défaut : `Project.status` = `ACTIVE`, `ProjectMembership.role` = `EDITOR`, `ProjectCategory.is_active` = `True`.
* [ ] `create_project` crée le projet et son créateur en `OWNER` dans une seule transaction ; un projet invalide (slug en double, catégorie manquante) n'écrit rien, ni projet ni adhésion.
* [ ] Retirer ou rétrograder le dernier `OWNER` est refusé avec un message en français, l'adhésion restant inchangée en base ; avec deux `OWNER`, c'est accepté ; une instance périmée (rôle changé en base entre-temps) ne contourne pas le contrôle.
* [ ] Un même utilisateur ajouté deux fois au même projet est refusé (`IntegrityError` en base, `ValidationError` par `full_clean()`).
* [ ] Supprimer un projet supprime ses adhésions ; supprimer une catégorie utilisée est refusé (`PROTECT`).
* [ ] `projects` n'importe ni `budget` ni `inventory` (vérifié par grep).
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
