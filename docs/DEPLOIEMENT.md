# Mise à jour de Folio sur le home lab

Procédure pour déployer une nouvelle version du code sur le serveur, qui tourne avec Podman
et `podman compose` (fournisseur podman-compose). Toutes les commandes se lancent **sur le
serveur, depuis la racine du dépôt**.

Les choix de déploiement (image, volumes, port, `tailscale serve`) sont décrits dans
`docs/SPEC.md` section 2 ; ce fichier ne décrit que la marche à suivre.

## Avant de commencer

- **Fournisseur compose** : si le paquet `docker-compose-plugin` est installé sur le serveur,
  `podman compose` choisit `docker-compose`, qui échoue faute de socket Podman. Forcer
  podman-compose pour toute la session :

  ```sh
  export PODMAN_COMPOSE_PROVIDER=podman-compose
  ```

  `podman compose version` indique le fournisseur utilisé.
- **Port** : `FOLIO_HOST` et `FOLIO_PORT` doivent figurer dans le `.env` du serveur (ou être
  redonnés à chaque `up`), sinon le port retombe sur `127.0.0.1:8000` et `tailscale serve` peut
  ne plus trouver l'application.
- **Le code doit être poussé** : sur la machine de développement, `git status -sb` doit
  afficher `## master...origin/master` sans `[ahead N]`.
- **Accès du serveur à GitHub** (mis en place le 2026-12-13) : le dépôt du serveur (`root`,
  `~/Folio`) lit GitHub par une **clé de déploiement** en lecture seule,
  `/root/.ssh/folio_deploy`, enregistrée dans les « Deploy keys » du dépôt Folio. L'alias
  `github-folio` de `/root/.ssh/config` (`HostName github.com`, `User git`, `IdentityFile`,
  `IdentitiesOnly yes`, fichier en `600`) la désigne, et `origin` vaut
  `git@github-folio:ikigami0513/Folio.git`. Test : `ssh -T git@github-folio` doit répondre
  `Hi ikigami0513/Folio!`. Un « Repository not found » au `fetch` signifie que GitHub a
  reconnu une autre clé, sans accès au dépôt : URL sans l'alias, ou alias absent de
  `/root/.ssh/config`. GitHub refuse une clé déjà enregistrée ailleurs (« Key is already in
  use ») : une clé par dépôt.

## Procédure de mise à jour

```sh
# 1. Sauvegarde à chaud, avant tout changement (le service doit tourner)
sh scripts/backup_db.sh                    # affiche backups/<date>_<heure>/

# 2. Récupérer le code
git pull
git log --oneline -1                       # doit être le dernier commit poussé

# 3. Reconstruire l'image et RECRÉER le conteneur
podman compose up -d --build --force-recreate

# 4. Vérifier
podman compose logs folio                  # migrations éventuelles, puis démarrage de Gunicorn
curl -sI http://127.0.0.1:${FOLIO_PORT:-8000}/admin/   # 302 attendu
```

Puis ouvrir l'admin dans le navigateur et contrôler qu'une nouveauté de la version est bien
visible (un 302 prouve seulement que le service répond, pas qu'il exécute le nouveau code).

### Pourquoi `--build --force-recreate`

- **`git pull` et un simple redémarrage ne suffisent pas** : le code est copié *dans l'image*
  (`build: .` dans `docker-compose.yml`). Tant que l'image n'est pas reconstruite, le conteneur
  exécute l'ancien code.
- **`--build`** reconstruit l'image `localhost/folio:latest`. Les couches inchangées (les
  dépendances, si `poetry.lock` n'a pas bougé) sont reprises du cache ; seules celles du code
  sont refaites, `collectstatic` compris.
- **`--force-recreate`** est indispensable avec podman-compose : il ne compare pas l'image du
  conteneur existant à celle qui vient d'être construite. Sans cette option, il garde le
  conteneur `folio_folio_1` et le redémarre **sur l'ancienne image** : l'admin répond (302),
  mais avec l'ancienne interface (constaté le 2026-12-11).
- **Les données ne bougent pas** : la base et les fichiers sont dans les volumes nommés
  `folio_db` et `folio_media`, gardés quand le conteneur est recréé.
- **Les migrations sont automatiques** : `scripts/entrypoint.sh` lance `migrate --noinput`
  avant Gunicorn, à chaque démarrage du conteneur.
- **Coupure** : quelques secondes, le temps que le nouveau conteneur démarre.

### Vérifier que le conteneur tourne sur la nouvelle image

En cas de doute (ancienne interface après la mise à jour) :

```sh
podman images localhost/folio                                  # date de l'image
podman inspect folio_folio_1 --format '{{.Image}} {{.Created}}'
podman inspect localhost/folio:latest --format '{{.Id}}'
```

Si l'identifiant d'image du conteneur (`.Image`) diffère de l'`Id` de `localhost/folio:latest`,
le conteneur n'a pas été recréé : relancer `podman compose up -d --force-recreate`.

Le cache du navigateur n'est pas en cause pour les pages de l'admin : elles sont produites par
le serveur à chaque requête.

## Revenir à la version précédente

Revenir à l'ancien commit et reconstruire **ne suffit pas** : les migrations déjà appliquées
ne sont pas annulées, et l'ancien code ne connaîtrait pas les nouvelles tables ou colonnes. Il
faut repartir de la sauvegarde de l'étape 1.

```sh
# 1. Revenir au code de la version précédente
git checkout <commit précédent>

# 2. Arrêter l'application et supprimer les volumes (DESTRUCTIF : la sauvegarde doit exister)
podman compose down
podman volume rm folio_db folio_media

# 3. Reconstruire l'ancienne image, restaurer dans des volumes neufs, relancer
podman compose build
sh scripts/restore_backup.sh backups/<date>_<heure>
podman compose up -d --force-recreate
```

`scripts/restore_backup.sh` refuse des volumes non vides : il n'écrase jamais rien, d'où la
suppression préalable. Ne jamais lancer `up` avant la restauration : il créerait une base vide
dans les volumes neufs.

## À ne jamais faire sur le serveur

- **`podman compose down -v`** : supprime les volumes `folio_db` et `folio_media`, donc la base
  et tous les fichiers.
- **Définir `DATABASE_PATH` ou `MEDIA_ROOT` dans le `.env` du serveur** : l'image les fait déjà
  pointer vers les volumes ; tout autre chemin mettrait les données hors des volumes.
