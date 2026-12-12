# Ticket 011 — App `projects` : modèle `Task`, `ProjectMembership.user` en `PROTECT`, `budget_limit` positif

- **Référence** : `docs/ROADMAP.md` ticket 011 / `docs/ARCHITECTURE_MASTER.md` section 8.1 (`Project`, `ProjectMembership`, `Task`) et journal (section 11, entrées du 2026-12-12 : points ouverts n° 1 et 2 tranchés)
- **Mode recommandé** : `Autonome` *(points ouverts n° 1 et 2 tranchés le 2026-12-12)*
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Le ticket 009 a créé `ProjectCategory`, `Project`, `ProjectMembership` et `services/projects.py` (dernier `OWNER` protégé). Le ticket 010 a ajouté `projects/permissions.py` (rôles seulement : `get_role`, `can_*`, `get_accessible_projects`, `get_editable_projects`). Aucun admin n'existe encore (ticket 015), donc aucune donnée réelle de `projects` n'existe.

## Objectif
Ajouter le modèle `Task` de la section 8.1 (statut, priorité, durée, énergie, responsable membre du projet, `completed_at` automatique) et appliquer les deux décisions du 2026-12-12 : `ProjectMembership.user` en `PROTECT`, `Project.budget_limit >= 0`. Le tout dans une seule migration `0002`.

## Périmètre autorisé
* **À créer / modifier :**
  * `projects/models.py` : `Task` et ses classes de choix au niveau du module ; `ProjectMembership.user` en `PROTECT` ; `Project.budget_limit` avec validateur et contrainte
  * `projects/migrations/0002_*.py` (générée par `makemigrations projects`)
  * `projects/tests/test_tasks.py` (nouveau), `projects/tests/factories.py` (`make_task`), `projects/tests/test_models.py` (`PROTECT` de l'utilisateur, `budget_limit` seulement)
  * `docs/ROADMAP.md` (cocher 011), `CLAUDE.md` (« Carte du code » : lignes `projects/models.py` et `projects/tests/`)
* **Hors périmètre (ne PAS modifier) :**
  * `projects/permissions.py`, `projects/services/projects.py` (point ouvert n° 3, responsable retiré du projet : ticket 016)
  * `docs/ARCHITECTURE_MASTER.md` (déjà à jour)
  * `SessionLog`, `ProjectDecision`, `ExternalLink` (012), `SupplyItem` (013) ; admin, menu, dashboard
  * `accounts`, `documents`, `budget`, `inventory`, `config/`

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, code en anglais, `verbose_name`, libellés et messages en français, messages en constantes `*_MESSAGE`, aucune donnée personnelle).
* **Classes de choix** (`TextChoices`, au niveau du module) : `TaskStatus` (`TODO`, `IN_PROGRESS`, `WAITING`, `DONE`), `TaskPriority` et `EnergyLevel` (deux classes distinctes, `LOW` / `MEDIUM` / `HIGH`, libellés français propres à chacune), `DurationBucket` aux valeurs stockées `15M`, `30M`, `1H`, `2H_PLUS` et aux noms `MIN_15`, `MIN_30`, `HOUR_1`, `HOURS_2_PLUS` (un nom de membre ne peut pas commencer par un chiffre).
* **`Task`** : champs, `on_delete` et `related_name` exactement comme la section 8.1 (`project` en `CASCADE` `"tasks"`, `assignee` en `SET_NULL` `"assigned_tasks"`, `documents` M2M `related_name="tasks"`) ; `Meta.ordering = ["pk"]` ; `__str__` = `title`.
* **`completed_at`**, dans `Task.save()` : posé à `timezone.now()` au passage à `DONE` s'il est vide, conservé tant que la tâche reste `DONE`, remis à `None` sinon. Appeler `timezone.now()` par `from django.utils import timezone` pour que les tests puissent patcher `django.utils.timezone.now` (horloge figée, jamais de comparaison approximative). La docstring dit qu'un `QuerySet.update(status=...)` contourne cette règle et que les changements de statut passent par `save()`.
* **`Task.clean()`** : si `assignee_id` **et** `project_id` sont renseignés, l'utilisateur doit avoir une adhésion au projet (tout rôle), sinon `ValidationError({"assignee": ASSIGNEE_NOT_MEMBER_MESSAGE})`. Tester les identifiants, jamais `self.project` (qui lève `RelatedObjectDoesNotExist` sur une tâche sans projet). `save()` n'appelle pas `full_clean()` (validation par le formulaire de l'admin, ticket 016).
* **`ProjectMembership.user` en `PROTECT`** : mettre à jour la docstring de la classe (on désactive un compte ou on le retire par `remove_member`, on ne le supprime pas).
* **`Project.budget_limit`** : `MinValueValidator(Decimal("0.00"), message=BUDGET_LIMIT_NEGATIVE_MESSAGE)` et `CheckConstraint` `project_budget_limit_not_negative` (`Q(budget_limit__gte=Decimal("0.00")) | Q(budget_limit__isnull=True)`, `violation_error_message=BUDGET_LIMIT_NEGATIVE_MESSAGE`), sur le modèle des contraintes d'`inventory/models.py`. `0` est accepté.
* `IntegrityError` / `ProtectedError` attendue dans un test : entourer de `transaction.atomic()` (piège de `CLAUDE.md`).

## Critères d'acceptation
* [ ] `Task` : valeurs par défaut (`TODO`, `MEDIUM`, `30M`, `MEDIUM`), libellés français des choix, `CASCADE` depuis `Project`, `SET_NULL` depuis l'utilisateur (responsable non membre, créé sans passer par `full_clean()`, puis supprimé), documents rattachables.
* [ ] `completed_at` posé à `DONE` (horloge figée), conservé si la tâche reste `DONE` et est réenregistrée, remis à `None` à la réouverture, posé à la création directe en `DONE`.
* [ ] `full_clean()` : responsable non membre refusé sous `assignee`, membre accepté pour chaque rôle, vide accepté, membre d'un autre projet refusé, tâche sans projet sans plantage.
* [ ] Suppression d'un utilisateur membre d'un projet refusée par `ProtectedError` ; utilisateur sans adhésion supprimable.
* [ ] `budget_limit` : `-0.01` refusé par `full_clean()` (sous le champ) et en base (`IntegrityError` par `objects.filter().update()`), `0.00` et `NULL` acceptés.
* [ ] Migration `0002` générée ; `makemigrations --check --dry-run` sans changement.
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
