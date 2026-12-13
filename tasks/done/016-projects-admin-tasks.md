# Ticket 016 — App `projects` : admin des tâches, du journal et des liens, cloisonné par rôle

- **Référence** : `docs/ROADMAP.md` ticket 016 / `docs/ARCHITECTURE_MASTER.md` sections 8.1 (`Task`, `SessionLog`, `ProjectDecision`, `ExternalLink`), 8.2 (règle ET), 8.3 (`TaskAdmin`, `SessionLogAdmin`, `ProjectDecisionAdmin`, `ExternalLinkAdmin`, `ExternalLinkInline`), 9 (menu, groupe 5)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
Le ticket 015 a créé `projects/admin.py` : `ProjectAdmin` (règle « permission Django ET rôle », `get_queryset` = `get_accessible_projects`, `PermissionDenied` sur `delete_selected` d'un projet non supprimable), `ProjectMembershipInline` passant par `change_member_role` / `remove_member`, `ProjectCategoryAdmin`, `LinkTypeAdmin` et le groupe « Projets & Chantiers » du menu. `remove_member()` vide déjà le responsable des tâches du membre retiré. Les objets rattachés à un projet (tâches, séances, décisions, liens) n'ont pas encore d'admin.

## Objectif
Ajouter `TaskAdmin` (filtres et actions de statut), `SessionLogAdmin`, `ProjectDecisionAdmin`, `ExternalLinkAdmin` et `ExternalLinkInline` sur `ProjectAdmin`, chacun cloisonné par le rôle sur le **projet parent** de l'objet. Ajouter leurs entrées au groupe « Projets & Chantiers » du menu.

## Périmètre autorisé
* **À créer / modifier :**
  * `projects/admin.py` (nouvelles classes ; `ProjectAdmin.inlines` reçoit `ExternalLinkInline`)
  * `config/navigation.py` (entrées Tâches, Journal de séances, Décisions, Liens externes dans le groupe 5)
  * `projects/tests/test_admin_children.py` (nouveau), `projects/tests/test_admin.py` si l'inline des liens change un test existant
  * `docs/ROADMAP.md` (cocher 016), `CLAUDE.md` (« Carte du code »)
* **Hors périmètre (ne PAS modifier) :**
  * `SupplyItemAdmin`, colonne « budget fournitures » (ticket 017) ; dashboard (018-019)
  * modèles, migrations, `permissions.py`, services ; les autres apps

## Contraintes clés
* **Règle ET, par le projet parent** (motif commun, par exemple un mixin `ProjectChildAdminMixin` sans méthode propre à un modèle) :
  * `get_queryset` = objets dont `project` est dans `get_accessible_projects(request.user)` (`project__in=` une sous-requête, jamais une liste Python) ; `list_select_related` pour le projet.
  * `has_view_permission(obj)` = `super()` et `can_view_project(user, obj.project)` ; `has_change_permission(obj)` et `has_delete_permission(obj)` = `super()` et `can_edit_project(user, obj.project)` (un `EDITOR` gère tâches et journal) ; `delete_selected` refusé par `PermissionDenied` dès qu'un objet coché n'est pas modifiable (même motif que `ProjectAdmin._check_deletable`).
  * Champ `project` du formulaire : `formfield_for_foreignkey` limité à `get_editable_projects(request.user)` (un `VIEWER` ne crée rien dans un projet qu'il lit seulement) ; `has_add_permission` = permission Django seule.
  * **Aucun nom de projet ou de tâche d'un non-membre visible** (section 8.2 : « ni visibilité dans les listes déroulantes ») : filtre `project` de chaque liste par `admin.RelatedOnlyFieldListFilter` (le `RelatedFieldListFilter` par défaut liste **tous** les projets) ; champ `task` d'`ExternalLink` limité par `formfield_for_foreignkey` aux tâches des projets de `get_editable_projects(request.user)`, et dans `ExternalLinkInline` aux tâches du projet parent (`get_formset(request, obj)`).
* **`TaskAdmin`** : filtres `project`, `status`, `duration_bucket`, `energy_level`, `priority`, `assignee` ; `autocomplete_fields = ["documents"]` ; actions « Marquer comme terminée », « Passer en En cours », « Passer en En attente » par `save()` **tâche par tâche** (jamais `QuerySet.update(status=...)`, qui contourne `completed_at`), réservées à `change_task` et aux tâches modifiables (les autres ignorées avec un avertissement) ; le formulaire appelle `Task.clean()` (responsable non membre refusé sous `assignee`).
* **`SessionLogAdmin`** : ajout par `log_session()` (`next_step` en champ hors modèle, nommé autrement que `Project.next_action`) ; `author` posé à `request.user`, en lecture seule.
* **`ProjectDecisionAdmin`**, **`ExternalLinkAdmin`** : `author` / `created_by` posés à `request.user` à l'ajout ; `ExternalLink.clean()` (tâche d'un autre projet) affiché sous `task`.
* **`ExternalLinkInline`** (page de modification de `ProjectAdmin`) : `add/change/delete` = permission Django d'`externallink` et `can_edit_project` ; `view` = `view`/`change` et `can_view_project` ; `created_by` posé dans `save_formset` pour les nouvelles lignes.

## Critères d'acceptation
* [ ] Chaque liste ne montre que les objets des projets accessibles ; non-membre avec `view_*` : liste vide ; superuser : tout.
* [ ] `VIEWER` : lecture seule (POST 403) ; `EDITOR` : ajout, modification et suppression acceptés ; `delete_selected` mêlant un objet non modifiable refusé, rien de supprimé.
* [ ] Liste des projets du formulaire limitée aux projets modifiables.
* [ ] Nom d'un projet d'un non-membre (et titre de ses tâches) absent du filtre `project` des listes et des listes déroulantes `project` / `task`.
* [ ] Actions de statut : `completed_at` posé / vidé comme par `save()` ; objets non modifiables ignorés avec avertissement.
* [ ] Séance ajoutée par `log_session` : `next_action` du projet mise à jour si `next_step` saisi.
* [ ] Responsable non membre et lien vers une tâche d'un autre projet refusés sous le champ, rien d'écrit.
* [ ] Inline des liens sur `ProjectAdmin` : modifiable par `OWNER` / `EDITOR`, lecture pour `VIEWER`.
* [ ] Menu : nouvelles entrées à leur place, cachées sans permission, une seule active par page.
* [ ] Nombre de requêtes des listes constant (1 et 3 objets).
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
