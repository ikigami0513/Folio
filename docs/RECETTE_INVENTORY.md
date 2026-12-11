# Recette manuelle — extension `inventory` (ticket 008)

Scénario de recette de bout en bout de l'app `inventory` (`docs/ARCHITECTURE_MASTER.md`
sections 7 et 9), à dérouler dans un navigateur sur une instance de production (`DEBUG=False`,
Gunicorn, WhiteNoise, médias protégés) à base vierge, avec des données fictives saisies à la
main.

## État au 2026-12-11

**Scénario non déroulé dans un navigateur.** L'instance jetable `foliorecette` a été construite
et contrôlée (préparation P1 à P5 ci-dessous), mais l'auteur, connecté par un tunnel SSH, n'a
pas pu ouvrir `127.0.0.1:8002`. Décision de l'auteur : considérer les tests automatisés comme
suffisants pour clore le ticket 008 et **dérouler ce scénario sur le terrain, au déploiement
sur le home lab**. Les écarts relevés alors seront consignés dans le tableau de la fin.

Vérifié le 2026-12-11 sans navigateur :

- `check`, `makemigrations --check --dry-run`, `pytest` (467 tests) : verts.
- Les 326 classes CSS de `inventory/templates/inventory/dashboard.html` existent toutes dans le
  CSS précompilé d'Unfold (`styles.css` de django-unfold 0.112.0).
- Instance de production (`DEBUG=False`) : migrations jusqu'à `inventory.0002` appliquées au
  démarrage, `/admin/` → 302 (Gunicorn), CSS servi par WhiteNoise (`max-age=60`), `/media/…`
  sans session → redirection vers la connexion.

## Préparation (instance jetable sur le poste de développement)

- **P1.** Fichier de surcharge, hors du projet :
  ```yaml
  services:
    folio:
      environment:
        DEBUG: "False"
  ```
- **P2.** `PODMAN_COMPOSE_PROVIDER=podman-compose FOLIO_PORT=8002 podman compose -p foliorecette -f docker-compose.yml -f <surcharge> up -d --build`
- **P3.** Superutilisateur fictif : `... exec -T -e DJANGO_SUPERUSER_PASSWORD=... folio python manage.py createsuperuser --noinput --username admin --email admin@example.invalid`
- **P4.** Deux images fictives : un PNG (photo valide) et un GIF (extension refusée).
- **P5.** `curl -sI` : `/admin/` → 302, CSS statique → 200, `/media/x.png` sans session → 302.
- Navigateur en **fenêtre privée** (les cookies ignorent le port).
- Fin : `... down -v` (supprime les seuls volumes `foliorecette_*`).

Sur le home lab, les mêmes étapes s'appliquent à l'instance déployée : un superutilisateur et
des données fictives à supprimer ou désactiver après la recette.

## Scénario

Chaque étape : action, puis **résultat attendu**.

### A. Catalogue (superutilisateur)

1. Créer les inventaires « Atelier » et « Garage », les catégories « Visserie » et
   « Électronique ». **Slug pré-rempli.**
2. Article « Vis M4×20 » : Atelier, Visserie, bac ` a-4-2 `, quantité 50, alerte 10, photo PNG.
   **Code `A-4-2`, mouvement `INITIAL` +50 dans l'historique, quantité en lecture seule sur la
   fiche.**
3. « Résistance 10 kΩ » : Atelier, Électronique, bac `b-12`, quantité 5, alerte 10, état
   « Récupération ». **Badge « Stock bas ».**
4. « Perceuse » : Garage, bac `G-1`, quantité 1 ; « Fusible » : Atelier, bac `C-1-1`,
   quantité 0. **« Fusible » sans mouvement.**
5. Refus : bac `A 4`, bac `A`, quantité −1, photo `.gif`. **Message en français sous le champ,
   rien enregistré.**

### B. Mouvements de stock

6. « Vis M4×20 » → « Ajuster le stock » : entrée 20. **Stock 70.**
7. Sortie 75. **Refus stock insuffisant, rien écrit.** Sortie 5. **Stock 65.**
8. Comptage 60. **Mouvement `ADJUSTMENT` −5.** Comptage 60 à nouveau. **Refus (quantité
   inchangée).** Sortie 0. **Refus.**
9. Liste : cocher « Fusible » et « Perceuse », « Retirer 1 unité ». **Perceuse à 0, Fusible
   refusé sans bloquer l'autre.** Puis « Ajouter 1 unité » sur les deux.
10. Liste des mouvements : **pas de bouton d'ajout, fiche en lecture seule.** Supprimer
    « Vis M4×20 » : **refus `PROTECT`, sans mention de droit manquant.**

### C. Recherche et filtres

11. Rechercher `m4`, `A-4`, `Garage` ; filtres inventaire, catégorie, état, « Stock bas »,
    « Actif ». **Résultats cohérents.**

### D. Tableau de bord

12. `/admin/` : **onglets Finances puis Inventaire, Finances actif.** Finances → période
    2026-11 → Inventaire → retour : **`period=2026-11` conservé.**
13. Inventaire → sélecteur « Atelier » : **reste sur `tab=inventory`, cartes et répartition
    filtrées.**
14. Liens « Stock bas » (ligne de la répartition, carte d'Atelier) : **la liste montre exactement
    les articles du tableau d'alertes ; aucun lien sur la carte « Tous » ni sur un nombre nul.**
15. Mouvements 7 jours et 15 derniers mouvements : **cohérents avec la partie B.**
16. Désactiver « Fusible », puis l'inventaire « Garage » : **absents des compteurs et du
    sélecteur ; `?inventory=garage` → mention d'inventaire inconnu ou inactif.**
17. URL de la photo : **servie `inline` ;** dans une autre fenêtre privée, sans session :
    **redirection vers la connexion.**

### E. Compte limité

18. Créer le staff `testeur` avec la seule permission `inventory.view_inventoryitem` ; s'y
    connecter dans une autre fenêtre privée.
19. **Onglet Inventaire seul (`?tab=finances` y retombe), ni carte ni tableau de mouvements,
    menu réduit à « Articles », ni « Ajuster le stock » ni actions ±1, photo visible.**

### F. Thèmes

20. Tableau de bord, liste (badges) et « Ajuster le stock » en thème clair puis sombre.
    **Contrastes lisibles, aucun bloc blanc en sombre.**

### G. Clôture

21. `check`, `makemigrations --check --dry-run`, `pytest` ; arrêt de l'instance jetable.

## Écarts constatés

| Étape | Écart | Suite (corrigé / accepté / reporté) |
|---|---|---|
| — | Aucun relevé : scénario reporté au déploiement sur le home lab | — |
