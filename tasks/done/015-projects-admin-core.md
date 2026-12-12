# Ticket 015 — App `projects` : admin des projets, catégories, types de liens et adhésions, cloisonné par rôle

- **Référence** : `docs/ROADMAP.md` ticket 015 / `docs/ARCHITECTURE_MASTER.md` sections 8.1 (`ProjectMembership` : retrait d'un membre et responsable des tâches), 8.2 (« Permissions Django et rôles se combinent (ET) »), 8.3 (`ProjectAdmin`), 9 (menu latéral, groupe 5) et journal (section 11, entrées du 2026-12-12 sur le point ouvert n° 3 et les colonnes de `ProjectAdmin`)
- **Mode recommandé** : `Autonome`
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
`projects` a ses modèles (`ProjectCategory`, `Project`, `ProjectMembership`, `Task`, journal, `LinkType`, `SupplyItem`), ses services (`create_project`, `change_member_role`, `remove_member`, `log_session`, `create_supply`, `consume_supply_from_inventory`) et `projects/permissions.py` (rôles seulement : `can_view_project`, `can_edit_project`, `can_manage_members`, `can_delete_project`, `get_accessible_projects`, `get_editable_projects`). Aucun `projects/admin.py` n'existe encore ; le menu latéral (`config/navigation.py`) n'a pas de groupe « Projets & Chantiers ». `remove_member` ne touche pas aux tâches : le responsable retiré resterait `assignee` et `Task.clean()` refuserait ensuite la tâche (point ouvert n° 3, tranché le 2026-12-12 : piste A).

## Objectif
Créer `projects/admin.py` avec `ProjectCategoryAdmin`, `LinkTypeAdmin` et `ProjectAdmin` (inline `ProjectMembershipInline`), où chaque droit = permission Django du modèle **ET** rôle sur le projet. Ajouter le groupe « Projets & Chantiers » au menu latéral (Projets, Catégories de projets, Types de liens). `remove_member()` vide le responsable des tâches du projet confiées au membre retiré.

## Périmètre autorisé
* **À créer / modifier :**
  * `projects/admin.py` (nouveau)
  * `projects/services/projects.py` : dans `remove_member`, même `atomic()`, après le contrôle du dernier `OWNER` et avant la suppression de l'adhésion, `assignee` vidé des tâches **de ce projet** confiées à ce membre (`Task` est un modèle de `projects` : un `QuerySet.update(assignee=None)` est permis ; il ne contourne que la règle de `completed_at`, sans objet ici)
  * `config/navigation.py` (groupe 5, entre « Inventaire & Stock » et « Administration », entrées cachées sans permission `view` / `change`, comme les autres groupes)
  * `budget/tests/test_admin_internal_transfers.py` : **obligatoire**, `test_groups_follow_the_architecture_document` compare la liste entière des groupes (ajouter « Projets & Chantiers »)
  * `projects/tests/test_admin.py` (nouveau), `projects/tests/test_projects.py` (retrait et responsable)
  * `docs/ROADMAP.md` (cocher 015), `CLAUDE.md` (« Carte du code » : `projects/admin.py`, `projects/services/projects.py`, `config/navigation.py`, tests)
* **Hors périmètre (ne PAS modifier) :**
  * `TaskAdmin`, `SessionLogAdmin`, `ProjectDecisionAdmin`, `ExternalLinkAdmin`, `ExternalLinkInline` (ticket 016) ; `SupplyItemAdmin` et la colonne « budget fournitures » (ticket 017) ; dashboard (018-019)
  * modèles, migrations, `permissions.py` et les autres services de `projects` ; les autres apps (hors fichier de test du menu ci-dessus)

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (admin Unfold, libellés en français, aucune écriture hors services quand un service existe).
* **Règle ET de `ProjectAdmin`** :
  * `get_queryset` = `get_accessible_projects(request.user)` (non-membre : liste vide, même avec `view_project`).
  * `has_view_permission(request, obj=None)` = `super().has_view_permission(request, obj)` (donc `view` **ou** `change`) et, si `obj` est donné, `can_view_project`. `has_change_permission` = `super()` et, si `obj`, `can_edit_project`. `has_delete_permission` = `super()` et, si `obj`, `can_delete_project`. Sans `obj` (liste, menu), seule la permission Django compte : `get_queryset` choisit les projets.
  * `has_add_permission` = permission Django seule (le créateur devient `OWNER`).
  * **Suppression en masse** : l'action `delete_selected` de Django n'appelle `has_delete_permission(request)` que **sans objet**, donc sans le rôle. `delete_queryset` (ou `get_deleted_objects`, qui sert aussi à la page de confirmation) refuse par `PermissionDenied` dès qu'un projet coché n'est pas supprimable selon `can_delete_project` ; rien n'est supprimé.
  * Projet hors de `get_queryset` (non-membre) : l'admin redirige vers l'accueil avec le message « n'existe pas » (comportement de Django pour un objet absent du `QuerySet`), sans afficher le nom du projet. C'est le comportement attendu et testé.
* **Colonnes de `ProjectAdmin`** : nom, catégorie, statut (badge Unfold, `""` jamais `None`), `next_action`, **tâches ouvertes** (statut autre que `DONE`) par `annotate(Count("tasks", filter=~Q(tasks__status=TaskStatus.DONE)))` dans `get_queryset` (jamais une requête par ligne) ; `list_select_related = ["category"]` ; `prepopulated_fields = {"slug": ("name",)}` ; `autocomplete_fields = ["category", "documents"]`.
* **Ajout** : `save_model` appelle `create_project(created_by=request.user, ...)` sans `documents` (refusé par `TypeError`), puis recopie l'objet créé dans `obj` (même motif que `InventoryItemAdmin` / `TransactionAdmin`) ; `documents` rattachés ensuite par `save_related`.
* **`ProjectMembershipInline`** (page de modification seulement) :
  * Règle ET sur le modèle de l'inline : `has_add/change/delete_permission` = permission Django sur `projectmembership` (`add_` / `change_` / `delete_projectmembership`) **et** `can_manage_members` sur le projet parent ; `has_view_permission` = `view` ou `change` de `projectmembership` et `can_view_project` (sinon l'inline disparaît).
  * `user` en lecture seule sur une adhésion existante (changer l'utilisateur d'une ligne contournerait les services).
  * `save_formset` n'enregistre jamais le formset directement pour un changement de rôle ou un retrait : `change_member_role()` / `remove_member()`, ligne par ligne ; une `ValidationError` du service (dernier `OWNER`) devient un message d'erreur, sans 500 et sans bloquer les autres lignes. Un ajout d'adhésion passe par `full_clean()` (unicité projet + utilisateur) puis `save()`.
* **`remove_member`** : le vidage des responsables est dans le même `atomic()` que la suppression : un retrait refusé (dernier `OWNER`) ne touche à aucune tâche ; seules les tâches **du projet** sont touchées, celles du même utilisateur dans d'autres projets ne changent pas.
* `ProjectCategoryAdmin` et `LinkTypeAdmin` : recherche par nom (requise pour l'autocomplétion), filtre `is_active`.
* Superuser : accès complet par `permissions.py`, sans cas particulier dans l'admin.

## Critères d'acceptation
* [ ] Liste des projets : un `OWNER`, `EDITOR` et `VIEWER` voient leurs projets seulement ; un non-membre avec `view_project` voit une liste vide ; un superuser voit tout.
* [ ] Colonne « tâches ouvertes » : `TODO`, `IN_PROGRESS` et `WAITING` comptées, `DONE` exclue, `0` pour un projet sans tâche.
* [ ] Projet non accessible → redirection vers l'accueil de l'admin, nom du projet absent de la réponse ; `VIEWER` : page en lecture seule, POST refusé ; `EDITOR` : modification acceptée, suppression refusée (page et action `delete_selected`) ; `OWNER` : suppression acceptée.
* [ ] `EDITOR` titulaire de `delete_project` : `delete_selected` sur son projet refusé, rien de supprimé.
* [ ] Sans la permission Django (`change_project`…), un `OWNER` ne peut pas modifier : règle ET vérifiée.
* [ ] Ajout d'un projet : créateur `OWNER` (par `create_project`), refus de validation sans écriture.
* [ ] Inline des adhésions : modifiable par l'`OWNER` seul ; `user` non modifiable sur une ligne existante ; rétrogradation ou retrait du dernier `OWNER` refusé en message, rien d'écrit pour cette ligne ; changement de rôle valide appliqué.
* [ ] `remove_member` : tâches du projet confiées au membre retiré sans responsable ; tâches des autres membres et du même utilisateur dans un autre projet inchangées ; retrait refusé (dernier `OWNER`) sans tâche modifiée ; la tâche passe ensuite `full_clean()`.
* [ ] Menu : groupe « Projets & Chantiers » présent à sa place, entrées cachées sans permission.
* [ ] Nombre de requêtes de la liste constant (1 et 3 projets, avec des tâches).
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`
