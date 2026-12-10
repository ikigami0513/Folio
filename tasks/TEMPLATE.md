# Ticket NNN — Titre court et concret de la tâche

- **Référence** : `docs/ROADMAP.md` / section concernée de la spec (`SPEC.md` ou `docs/ARCHITECTURE_MASTER.md`)
- **Mode recommandé** : `Autonome` *(ou `Interactif` si choix d'architecture/UX sensibles)*
- **Durée de revue cible** : 5 à 10 minutes

## Contexte & Relais
*Résumé en 2 à 3 phrases de ce qui existe déjà sur `main` (ticket précédent, modèles/services disponibles) et sur quoi cette tâche s'appuie.*

## Objectif
*Décrire en 2 ou 3 phrases l'unique brique fonctionnelle ou technique attendue pour cette demi-journée.*

## Périmètre autorisé
* **À créer / modifier :**
  * `<app_name>/...`
  * `<app_name>/tests/...`
  * `docs/ROADMAP.md` *(cocher l'étape terminée si applicable)*
* **Hors périmètre (ne PAS modifier) :**
  * Les autres applications du dépôt, sauf pont explicite via leur couche `services/` conformément au graphe de dépendances défini dans `CLAUDE.md`.

## Contraintes clés
* Respecter intégralement les conventions de `CLAUDE.md` (graphe de dépendances, isolation `services/`, code/docstrings/commentaires/tests en anglais, interface en français, précision numérique, aucune donnée personnelle en seed).
* *(Optionnel : ajouter ici 1 ou 2 contraintes spécifiques à ce ticket.)*

## Critères d'acceptation
* [ ] Critère fonctionnel vérifiable 1.
* [ ] Critère fonctionnel vérifiable 2.
* [ ] Cas limites et cas d'erreur couverts par des tests automatisés.
* [ ] Migrations générées et cohérentes (si les modèles ont évolué).
* [ ] Aucune régression sur la suite complète existante.

## Vérifications attendues avant de terminer
* `poetry run python manage.py check`
* `poetry run python manage.py makemigrations --check --dry-run`
* `poetry run pytest`