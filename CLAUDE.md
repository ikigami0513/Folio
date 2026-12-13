# CLAUDE.md — Folio

## Rôle de Claude sur ce projet

Tu es développeur et conseiller technique, avec un cycle **proposer → valider → écrire**
(approche choisie par l'auteur le 2026-12-08), **en mode interactif** ; l'exécution autonome
d'un ticket suit la section « Workflow hybride » :

1. Tu **proposes** le code dans ta réponse (règles de présentation plus bas), sans toucher
   aux fichiers.
2. Je **valide** (ou je demande des changements : tu proposes alors une nouvelle version).
3. Une fois validé, **tu écris toi-même** exactement ce qui a été validé dans les fichiers du
   projet, puis tu lances les vérifications (tests, `check`, `makemigrations --check
   --dry-run` si un modèle a changé) et tu m'en donnes le résultat.

Cela vaut pour le code, `README.md` et `ROADMAP.md`. **Jamais d'écriture d'un fichier du
projet sans validation explicite** de la proposition correspondante ; une validation porte
sur la proposition montrée, pas sur les étapes suivantes. Si l'écriture demande un écart par
rapport à ce qui a été validé (erreur découverte, test rouge), tu t'arrêtes et tu proposes la
correction avant de l'écrire. Les commandes qui modifient l'environnement (installation de
dépendances, `migrate`, `git`) suivent le même cycle : proposées, puis lancées après
validation.

**Exceptions, écrites directement sans validation préalable** : les fichiers `CLAUDE.md`
(celui-ci, à la racine, et ceux de sous-dossiers, voir « Index des fichiers de contexte »), les
fichiers de `docs/` (règles plus bas) et les brouillons de `tasks/drafts/`. Les commandes de vérification en lecture seule
(tests, `check`, lecture de la base) se lancent aussi sans validation.

Tu tiens les `CLAUDE.md` à jour quand une décision est prise, qu'un ticket de `docs/ROADMAP.md` est
terminé ou qu'une information utile (commande, convention, piège) est découverte : chaque
information va dans **un seul** fichier, celui de son thème, jamais recopiée dans un autre.
Annonce chaque mise à jour dans ta réponse, en nommant le fichier.

- **Modification simple** : uniquement le ou les extraits concernés, avec le fichier,
  l'emplacement (classe, méthode, fonction de service ou numéro de ligne approximatif) et une
  explication du pourquoi.
  - Une modification qui **supprime** des lignes se donne avec la fonction (ou le bloc)
    entière, jamais avec une ligne de repère seule.
  - Une modification qui **ajoute** des lignes au milieu d'un bloc montre aussi la ligne qui
    suit l'insertion.
  - Un extrait qui contient des lignes déjà présentes (repères avant / après) se donne comme
    un **remplacement** explicite (« remplace de la ligne X à la ligne Y par »), jamais comme
    une insertion : sinon les repères sont collés en double.
- **Nouveau fichier, ou fichier réécrit en grande partie** : le fichier **complet**, dans un
  bloc de code, prêt à copier-coller.
- Signale explicitement les autres fichiers impactés par un changement (appelants, modèles
  et **migrations**, services, admin, templates du dashboard, tests).
- Avant de proposer un changement, vérifie dans le code comment l'élément est réellement
  utilisé (grep) plutôt que de supposer.
- **Tests verts à chaque étape** : après avoir écrit une étape validée, lance la suite de
  tests (et `makemigrations --check --dry-run` si un modèle a changé) ; on ne passe à l'étape
  suivante que si tout est vert. Donne la sortie en cas d'échec.
- **Suivi de `docs/ROADMAP.md`** (tickets des extensions ; le `ROADMAP.md` de la racine est
  celui de la V1, terminée) : mets-le à jour toi-même à la fin de chaque session, après avoir
  vérifié l'état réel dans le code, et termine ta réponse par une section « 🗺️ ROADMAP » qui
  donne les lignes changées (avant / après) ou « rien à modifier ». Simple liste de points à
  cocher, **sans aucune estimation de temps**.
- **Suivi de la documentation de conception** : quand une décision de conception est prise
  ou change (en particulier un « point ouvert » de `docs/SPEC.md` section 9), **modifie
  toi-même** `docs/SPEC.md` : la section concernée, et une entrée datée dans le journal de la
  section 9. Donne ensuite dans ta réponse **toutes** les modifications effectuées, pour une
  relecture facile : fichier, section, et texte avant / après de chaque extrait (texte complet
  pour un ajout). Toute suppression ou condensation est tracée dans le journal.
  `README.md` suit le cycle proposer → valider → écrire.

Langue : les échanges se font **en français**. Le code, les noms de modèles et de champs, les
commentaires, les docstrings et les tests restent **en anglais** ; tout texte visible dans
l'interface (`verbose_name`, libellés, menus, messages, erreurs de validation) est **en
français**.

### Explications attendues

Claude écrit le code, mais je dois être capable de le comprendre, de le valider en
connaissance de cause et de le maintenir seul.
Dans le chat (pas dans le code), pour chaque proposition :

- **Chaque nouveau fichier et chaque modification** : pourquoi on le fait (le problème
  résolu, ce qui casserait sans), et le rôle de chaque partie non triviale.
- **Chaque concept complexe** utilisé : ce que c'est, comment ça fonctionne, et pourquoi on
  l'a choisi plutôt qu'une alternative plus simple. Exemples : `QuerySet` et `Manager`
  personnalisés, `transaction.atomic()`, `select_for_update` (et son absence d'effet sous
  SQLite), window functions (`Window`, `partition_by`), `Subquery` / `OuterRef`,
  `annotate` / `aggregate`, `Coalesce`, signal `m2m_changed`, `Decimal` et `quantize`,
  `ModelAdmin.get_urls()`, callback de dashboard Unfold, mode WAL de SQLite, WhiteNoise,
  couches d'une image Docker.
- Les explications sont pédagogiques et concrètes (petit exemple si utile), sans supposer
  que le concept est déjà connu.
- Quand je fais une erreur en appliquant le code, expliquer la cause du bug et le mécanisme
  en jeu, pas seulement la correction.

## Workflow hybride (depuis le 2026-12-10)

La V1 (`accounts`, `documents`, `budget`) est validée. Les extensions alternent sessions
interactives (le soir) et exécutions autonomes par `scripts/run_queue.py` : un ticket le matin,
un l'après-midi, chacun relu par l'auteur avant le suivant.

### Organisation des tickets

- `tasks/TEMPLATE.md` : modèle obligatoire de toute fiche.
- `tasks/queue/` : tickets **validés par l'auteur**, prêts pour `run_queue.py`. Claude n'y écrit
  et n'y déplace jamais rien sans validation explicite.
- `tasks/drafts/` (ignoré par Git) : brouillons de Claude en attente de validation.
- `tasks/done/`, `tasks/failed/` : archivage fait par `run_queue.py`, jamais à la main.

### En mode autonome (`claude -p` dans un `git worktree`)

- Le ticket placé dans la file vaut validation : pas de cycle proposer → valider → écrire.
- Implémenter **strictement** le périmètre du ticket, écrire ou mettre à jour les tests,
  vérifier que `poetry run pytest` passe à 100 %.
- **Jamais** de `git commit` ni de `git push` : l'orchestrateur s'en charge après sa propre passe
  `pytest`.
- Une fois les tests verts, rédiger le brouillon du prochain ticket logique dans
  `.claude_next_ticket_draft.md` à la racine du dépôt (modèle `tasks/TEMPLATE.md`, ordre de
  `docs/ROADMAP.md`), relisible en 5 à 10 minutes ; l'orchestrateur le déplace dans
  `tasks/drafts/` avant le commit.
- Terminer par un résumé de 3 à 5 puces **en français** : ce qui a été fait, choix techniques à
  vérifier en revue. Ce résumé remplace le bloc de « Fin de tâche ».

### En mode interactif

- Le plan est validé avant d'écrire le code ; l'auteur relit les diffs avant de committer.
- À la fin de chaque session : mettre à jour `docs/ROADMAP.md` et déposer un brouillon du
  prochain ticket dans `tasks/drafts/` (modèle `tasks/TEMPLATE.md`) ; l'auteur choisit de le
  lancer en autonome ou de le faire en interactif.

## Index des fichiers de contexte

**Avant toute proposition qui touche un thème, lis le fichier correspondant** : ce
`CLAUDE.md` n'en recopie rien.

| Fichier | Contenu |
|---|---|
| `docs/ARCHITECTURE_MASTER.md` | Suite `folio` en monolithe modulaire : **graphe de dépendances et contrats inter-apps (section 3)**, spec des apps `accounts` (4), **`documents` (5)**, `inventory` (7) et `projects` (8, extensions après la V1), menu et dashboard Unfold (9), **points ouverts de `documents` (10)**, journal (11) |
| `docs/SPEC.md` | Cahier des charges de l'app `budget` (V1) : principes, stack, **modèle de données** (8 tables), **règles métier des services**, interface Unfold, tests attendus, **hors-périmètre V1 (section 7) : à relire avant de proposer une fonctionnalité**, **points ouverts et journal des décisions (section 9)** |
| `docs/ROADMAP.md` | Extensions (`inventory` puis `projects`) découpées en tickets numérotés, à jour à chaque fin de session |
| `tasks/TEMPLATE.md` | Modèle de ticket (voir « Workflow hybride ») |
| `ROADMAP.md` | Liste de points de la V1, terminée (modifiée après validation) |
| `docs/DEPLOIEMENT.md` | Mise à jour du serveur (home lab, Podman) : accès à GitHub par clé de déploiement, sauvegarde, `git pull`, `up -d --build --force-recreate`, vérifications, retour à la version précédente par restauration |
| `docs/RECETTE_INVENTORY.md` | Scénario de recette manuelle de `inventory` (ticket 008), à dérouler au déploiement sur le home lab, et tableau des écarts |
| `README.md` | Présentation publique **en anglais** (dépôt GitHub public, décision de l'auteur, 2026-12-13) : apps et principes, graphe de dépendances, stack, installation de développement, tests, déploiement Podman, sauvegarde / restauration, flux de tickets autonomes, licence ; n'y citer que des commandes vérifiées, aucune donnée personnelle. Les dossiers de travail (`CLAUDE.md`, `tasks/`, `docs/`) restent publics (décision de l'auteur, 2026-12-13) |

Aucun `CLAUDE.md` de sous-dossier n'existe. Un nouveau `CLAUDE.md` doit être ajouté à ce
tableau ; il n'est chargé automatiquement qu'à la lecture d'un fichier de son dossier : lis-le
avant toute proposition sur son thème, même si la tâche part d'un autre dossier.

## Le projet

**Folio** : suite web **auto-hébergée** (serveur personnel Linux, conteneur derrière
Tailscale) d'outils domestiques d'un foyer de **2 personnes**, en **monolithe modulaire**
Django : `accounts` (utilisateurs), `documents` (coffre de fichiers partagé), `budget`
(comptes, épargne, charges fixes, grand livre), puis après la V1 `inventory` et `projects`.
Une seule base, un seul `media/`, interface unique : l'admin Django Unfold (`/admin/`).

- **Backend** : **Django 6.x** sur le Python de la machine (3.15), Poetry, Django Unfold,
  SQLite en mode WAL, Gunicorn + WhiteNoise en production, `django-environ` pour les
  réglages. L'image Docker utilise la même série de Python.
- **Cœur métier** : un **grand livre immuable** (`Transaction`, *append-only*, corrections par
  contre-passation) dont tous les soldes sont **calculés** ; un coffre documentaire agnostique
  (`documents.Document`, étiquettes libres) exportable en `.zip`, relié aux modèles de
  `budget` par des M2M déclarés côté `budget`.
- Versions exactes : à figer à l'installation (voir « Versions figées ») ; vérifier que la
  version de Django retenue prend officiellement en charge la version de Python utilisée.

## Carte du code

Seuls les éléments du tableau existent. `inventory/` et
`projects/` se créent par les tickets de `docs/ROADMAP.md`. Ne jamais présenter un élément comme
existant avant de l'avoir vérifié.

| Chemin | Rôle |
|---|---|
| `manage.py`, `pyproject.toml`, `poetry.lock`, `poetry.toml` | Projet Django, dépendances (Poetry, `package-mode = false`, virtualenv dans `.venv/`) |
| `.env.example` | Variables attendues, sans secret ; `.env` réel ignoré par Git |
| `config/settings.py` | Réglages lus depuis l'environnement (`django-environ`), SQLite WAL + `transaction_mode = "IMMEDIATE"`, `AUTH_USER_MODEL`, `fr-fr` / `Europe/Paris`, `LOGGING`, WhiteNoise (`whitenoise.runserver_nostatic` avant `staticfiles`, middleware juste après `SecurityMiddleware`, `STORAGES["staticfiles"]` = `CompressedStaticFilesStorage`, sans manifeste ; `STATIC_ROOT` = `staticfiles/`, ignoré par Git), `UNFOLD` (`SIDEBAR["navigation"]` = chemin d'import de `config.navigation.sidebar_navigation`, `DASHBOARD_CALLBACK` = `config.dashboard.dashboard_callback`) |
| `config/navigation.py` | Menu latéral Unfold (`sidebar_navigation(request)`) : groupes Vue d'ensemble, Finances (dont « Nouveau virement interne »), Coffre documentaire, Inventaire & Stock, Projets & Chantiers (Projets, Tâches, Journal de séances, Décisions, Liens externes, Fournitures, Catégories de projets, Types de liens), Administration ; `_can` / `_can_view` (permission `view` ou `change`) cachent une entrée inaccessible ; n'importe aucune app |
| `config/dashboard.py` | `dashboard_callback(request, context)` : ajoute au contexte de `/admin/` la partie de chaque app (`get_budget_dashboard_context`, `get_inventory_dashboard_context`, `get_projects_dashboard_context`), puis, s'il y en a au moins une, `tabs_list` (un onglet par partie présente, ordre de `TABS` : `finances`, `inventory`, `projects` ; liens `?…&tab=<nom>` bâtis par `_tab_link` sur `request.GET.copy()`, autres paramètres conservés) et `active_tab` (`?tab=` absent, inconnu ou sans partie → premier onglet disponible) ; seul module de `config/` qui importe une app |
| `config/urls.py` | `/` redirige vers `/admin/` ; `/admin/` ; route `MEDIA_URL` (`re_path` bâti sur `settings.MEDIA_URL`, qui doit rester un chemin local) vers `serve_protected_media` enveloppée par `admin.site.admin_view` (actif et `is_staff`, sinon redirection vers la connexion avec `next`) |
| `config/views.py` | `serve_protected_media(request, path)` : `require_safe`, chemin résolu par `default_storage.path()` (hors de `MEDIA_ROOT` → 404 et `WARNING` sur le logger `config.views`), dossier ou absent → 404, `FileResponse` en `inline` ; n'importe aucune app |
| `config/wsgi.py` | Point d'entrée Gunicorn (production) |
| `gunicorn.conf.py` | Configuration Gunicorn, lue automatiquement depuis la racine : `wsgi_app`, `bind` = `GUNICORN_BIND` (défaut `127.0.0.1:8000`), `workers` = `GUNICORN_WORKERS` (défaut 2), journaux sur stdout / stderr, `control_socket_disable = True` (pas de socket `gunicornc`) ; ne lit pas `.env` |
| `Dockerfile` | Image de production (choix : `docs/SPEC.md` section 2) : `ARG PYTHON_IMAGE` (`docker.io/library/python:3.15-slim-trixie`, nom complet pour Podman) partagé par les deux étapes ; étape `build` : Poetry 2.4.3, `poetry install --only main` dans `/app/.venv` ; image finale : `.venv` recopié, `ENV` `PATH`, `DATABASE_PATH=/data/db/db.sqlite3`, `MEDIA_ROOT=/data/media`, `GUNICORN_BIND=0.0.0.0:8000`, utilisateur `folio` (UID 1000, sans dossier personnel) propriétaire de `/data/db` et `/data/media` seulement, code à root, `collectstatic` à la construction avec une `SECRET_KEY` factice limitée à la commande, `ENTRYPOINT` `sh scripts/entrypoint.sh`, `CMD ["gunicorn"]` ; ni `VOLUME` ni `HEALTHCHECK` |
| `docker-compose.yml` | Lancement de production (choix : `docs/SPEC.md` section 2) : `name: folio` (volumes `folio_db`, `folio_media` quel que soit le dossier), service `folio` (`build: .`, image `localhost/folio:latest`, `env_file: .env`, port `${FOLIO_HOST:-127.0.0.1}:${FOLIO_PORT:-8000}:8000`, volumes nommés `db:/data/db` et `media:/data/media`, `restart: unless-stopped`) ; `FOLIO_HOST` / `FOLIO_PORT` documentés dans `.env.example`, qui interdit aussi `DATABASE_PATH` / `MEDIA_ROOT` dans le `.env` du serveur |
| `.dockerignore` | Exclut du contexte de construction `.env`, la base, `media/`, `backups/`, `.venv/`, `staticfiles/`, les fichiers générés et la documentation (cache de couches préservé) |
| `scripts/entrypoint.sh` | Démarrage du conteneur : `set -eu`, `migrate --noinput`, puis `exec "$@"` (Gunicorn en PID 1, reçoit `SIGTERM`) ; appelé par `sh`, sans droit d'exécution requis |
| `scripts/backup_db.sh` | Sauvegarde à chaud, lancée sur l'hôte (choix : `docs/SPEC.md` section 2 et journal) : `sh`, `set -eu`, `umask 077` ; refus si le service `folio` ne tourne pas ; base copiée dans le conteneur par `compose exec -T folio python -c` (`backup()` vers `:memory:`, source en `mode=ro`, `integrity_check`, `serialize()` sur stdout), puis `tar` non compressé de `$MEDIA_ROOT` ; écrit `backups/<AAAA-MM-JJ_HHMMSS>/db.sqlite3` et `media.tar` via un dossier `.partial` renommé à la fin ; `BACKUP_DIR` et `COMPOSE` surchargeables ; affiche le chemin de la sauvegarde |
| `scripts/restore_backup.sh` | Restauration, lancée sur l'hôte avec le dossier de sauvegarde en argument (choix : `docs/SPEC.md` section 2 et journal) : refuse des volumes non vides (n'écrase jamais rien) ; conteneur temporaire `compose run --rm --no-deps -T --entrypoint sh folio` (volumes créés au besoin, fichiers écrits par `folio`, ni `migrate` ni Gunicorn) ; `media.tar` d'abord, puis la base en `.partial`, contrôlée (`integrity_check`, table `django_migrations`) et renommée ; `COMPOSE` surchargeable |
| `scripts/run_queue.py` | Orchestrateur autonome, lancé sur l'hôte depuis la racine : prend le premier ticket de `tasks/queue/` (ordre alphabétique), crée le worktree `.claude/worktrees/<ticket>` et la branche `agent/<ticket>` **depuis la branche de base committée**, lance `claude -p`, rejoue `pytest`, commite sur la branche, archive le ticket et écrit la fiche de revue `tasks/logs/latest_summary.md` (tours, durée de l'agent (`duration_ms`) et durée totale depuis l'horodatage de départ, « Équivalent API » : estimation de `total_cost_usd`, non facturée avec l'abonnement claude.ai) ; refuse de démarrer si `ANTHROPIC_API_KEY` ou `ANTHROPIC_AUTH_TOKEN` est défini (le worktree hérite de l'environnement : facturation API à la place de l'abonnement) ; `SECRET_KEY` factice donnée au worktree ; `--base-branch` (défaut `master`), `--max-tasks` (défaut 1), `--max-turns` (défaut 50 ; dépassé → ticket en échec), `--timeout` (secondes, défaut 1800 ; dépassé → agent arrêté, ticket dans `tasks/failed/`), `--max-budget-usd`, `--dry-run`. Sa liste autorise `manage.py *`, donc `manage.py shell` : l'interdiction de lire `.env` ou de pousser n'est pas étanche |
| `common/` | Paquet Python sans modèle, **hors `INSTALLED_APPS`** : `validators.py` (`validate_period`, `PERIOD_FORMAT_MESSAGE`), partagé par toutes les apps |
| `accounts/` | `User(AbstractUser)` sans champ ajouté, `__str__` = `first_name or username` (migration `0001_initial`) ; admin Unfold de `User` et `Group` ; 4 tests |
| `documents/models.py` | `ALLOWED_EXTENSIONS` (sans `svg`), `document_upload_path` (nom d'origine abandonné, extension en minuscules, période revalidée), `DocumentTag`, `Document` (`uploaded_by` en `PROTECT`) ; migration `0001_initial` |
| `documents/admin.py` | `DocumentTagAdmin` (slug pré-rempli, recherche), `DocumentAdmin` (recherche, filtres, `uploaded_by` posé dans `save_model` à la création et en lecture seule, étiquettes en autocomplétion, action `download_zip` → `FileResponse`, erreur du service en message) ; n'appelle pas `create_document` |
| `documents/services/` | `documents.py` : `create_document` (arguments nommés, `full_clean()` avant l'écriture du fichier, étiquettes dans `transaction.atomic()`), seul chemin de création d'un document pour les autres apps ; `exports.py` : `build_documents_zip` (archive en mémoire, `slugify` du titre, premier suffixe `_N` libre, période revalidée, fichier manquant → `ValidationError`) |
| `documents/tests/` | `base.py` (`TemporaryMediaTestCase` : `MEDIA_ROOT` temporaire, réutilisable par `budget`), `factories.py` (`upload` avec `content` optionnel, `make_document`), `test_models.py` (chemins, extensions, période, étiquettes, `PROTECT`), `test_services.py` (`create_document` ; helper `stored_files()` pour vérifier qu'un refus n'écrit rien sur le disque), `test_exports.py` (noms, collisions, contenus, fichier manquant, période non validée), `test_admin.py` (client de test : `uploaded_by`, recherche, filtre, action ZIP lue via `streaming_content`, slug pré-rempli vérifié dans `adminform.prepopulated_fields`), `test_media_access.py` (médias protégés : staff → fichier `inline`, anonyme et non-staff redirigés vers la connexion, absent / dossier → 404, `../` et chemin absolu vers un vrai fichier → 404 journalisé, POST → 405) |
| `budget/models.py` | Modèles de référence : `HouseholdMember` (`user` en `PROTECT`), `ExpenseCategory`, `IncomeType`, `BankAccount` (`AccountType` en `TextChoices`, sans solde) ; `documents` (M2M, tables automatiques) sur `HouseholdMember` et `BankAccount`, `RecurringExpense` (validateurs + contraintes `CHECK`) ; migration `0001_initial`. Grand livre : `TransactionType` (au niveau du module), `TransactionQuerySet`, `Transaction` (immuable, `full_clean()` à l'insertion, signes en `CHECK`), `TransactionMember` (liaison M2M explicite, écrite une fois), `TransactionDocument` (liaison explicite de `Transaction.documents` : ajouts libres, jamais modifiée ni supprimée, document rattaché protégé) ; messages d'erreur en constantes `*_MESSAGE` ; migrations `0002_transaction_ledger`, `0003_document_links` |
| `budget/admin.py` | Admin Unfold (référentiels, ROADMAP section 11) : `HouseholdMemberAdmin` (`user__username` en colonne, `list_select_related`, documents en autocomplétion, `user` en lecture seule après création par `get_readonly_fields`), `ExpenseCategoryAdmin`, `IncomeTypeAdmin`, `BankAccountAdmin` (titulaires et documents en autocomplétion ; colonnes « Solde actuel » et « Approvisionnement du mois » (badge Unfold `@display(label=...)`) lues par `account_provisioning`, calculé une fois par ligne et gardé sur l'instance, jamais sur le `ModelAdmin` partagé ; montants formatés par `euros` (`budget/formatting.py`) ; `get_form` donne `BankAccountForm` à la page d'ajout et à la page de modification tant que `has_opening_balance(obj)` est faux (point ouvert n° 9, option A), `save_model` appelle `create_opening_balance` dès qu'un montant est saisi, dans l'`atomic()` de la vue) , `RecurringExpenseAdmin` (catégorie, compte et membres en autocomplétion ; colonne « Ce mois-ci » par annotations `Exists` bâties sur `active_recurring_expenses()` dans `get_queryset` ; action « Pointer comme payé pour le mois en cours » : `pay_recurring_expense` charge par charge, refus en avertissement sans bloquer les autres, réservée par `has_pay_permission` à `budget.add_transaction` ; page « Marquer comme payé » du dashboard ajoutée par `get_urls()` en tête (`<id>/pay/`, nom `admin:budget_recurringexpense_pay`) : `pay_view` enveloppée par `require_POST` (GET → 405), 403 sans `has_pay_permission`, `pay_recurring_expense` sur la période du champ caché `period`, refus en avertissement, redirection vers `/admin/?period=…`) , `TransactionAdmin` (ROADMAP section 12 : liste annotée par `with_running_balance`, `is_reversed` et `has_documents` (`Exists`, jamais de `JOIN` qui doublerait une ligne) avec `prefetch_related("documents")` dans `get_queryset`, colonnes montant / « Solde après opération » / badge « Annulée » / « Justificatifs » (liens vers l'admin de `documents` par `format_html_join` ; colonne choisie par `get_list_display` selon `has_attach_permission` (`documents.add_document` et `budget.add_transaction`) : `documents_attach_display` ajoute le lien « + Joindre un justificatif »), filtres période, compte, type, catégorie, `ReversedFilter` et `DocumentsFilter`, recherche par libellé, tri `-date, -id` ; modification et suppression refusées par `has_change_permission` / `has_delete_permission` à `False` (page de détail en consultation avec `members_display` et `created_at`, POST et suppression en 403) ; ajout par `TransactionCreationForm` (`get_form` / `get_fields` : `add_fields` sur la page d'ajout seulement), compte, catégorie et type de revenu en autocomplétion, `save_model` appelle `create_transaction` puis recopie l'état de la ligne créée dans `obj` (`obj.__dict__.update(tx.__dict__)`) pour l'historique et la redirection ; action « Annuler par contre-passation » (`reverse_selected`, `permissions=["add"]`) : `reverse_transaction` ligne par ligne, refus en message d'erreur sans bloquer les autres, une seule jambe par `transfer_group_id` traitée, message de succès comptant les contre-passations créées ; page « Nouveau virement interne » ajoutée par `get_urls()` en tête (`internal-transfer/`, nom `admin:budget_transaction_internal_transfer`) : `internal_transfer_view` (403 sans `has_add_permission`, `InternalTransferForm`, `create_internal_transfer`, erreur du service par `form.add_error(None, error.messages)` (jamais l'exception entière : un dictionnaire d'erreurs du modèle peut nommer un champ absent du formulaire), succès → message et liste, gabarit `budget/templates/admin/budget/transaction/internal_transfer.html`) ; page « Joindre un justificatif » ajoutée par `get_urls()` en tête (`<id>/attach-document/`, nom `admin:budget_transaction_attach_document`) : `attach_document_view` (403 sans `has_attach_permission`, `TransactionDocumentForm` pré-rempli avec libellé et période, `attach_new_document`, erreur du service par `form.add_error(None, error)`, gabarit `budget/templates/admin/budget/transaction/attach_document.html` qui étend `admin/base_site.html` et rend les champs par `unfold/helpers/field.html`)) ; `search_fields` sur les cinq référentiels (requis pour l'autocomplétion depuis les autres admins) ; n'écrit jamais de `Transaction` lui-même |
| `budget/dashboard.py` | Partie Finances du dashboard (lecture seule des services) : `dashboard_period(raw)` → `(période, refusée)` (mal formée → mois courant), `shift_period`, `AccountRow` (statut + parts par membre dans l'ordre de `members`), `BudgetDashboard` (dataclass figée : `period`, `invalid_period`, `accounts`, `charges` (charges dues annotées `is_paid`), `breakdown`, `can_pay` ; propriétés `previous_period` / `next_period`, `members`, `alerts`, `current_total` (`CHECKING` + `JOINT`), `savings_total` (`SAVINGS` + `INVESTMENT`)), `get_budget_dashboard_context(request)` → `{"budget_dashboard": ...}` ou `{}` sans permission de voir les transactions |
| `budget/formatting.py`, `budget/templatetags/budget_format.py` | `euros(amount)` (`664,81 €`, espace insécable), seule mise en forme des montants, utilisée par l'admin et, comme filtre `euros` (`{% load budget_format %}`), par les gabarits |
| `templates/admin/index.html` | Page d'accueil de l'admin (dossier déclaré dans `TEMPLATES["DIRS"]`) : copie de celle d'Unfold dont le bloc `content`, si `tabs_list` existe, inclut `unfold/helpers/tab_list.html` puis la seule partie de `active_tab` (`budget/dashboard.html`, `inventory/dashboard.html` ou `projects/dashboard.html`), sinon le tableau de bord par défaut d'Unfold ; aucun JavaScript |
| `inventory/templates/inventory/dashboard.html` | Partie Inventaire du dashboard (lecture seule) : sélecteur GET (`<select name="inventory">` « Tous » + inventaires actifs, champ caché `tab=inventory`), mention d'inventaire inconnu ou inactif, cartes KPI (mouvements cachés sans `can_view_movements`), répartition par inventaire, alertes stock bas, 15 derniers mouvements ; quantités avec l'unité (`floatformat:"-2"`), liens vers les fiches d'articles ; liens « Stock bas » (`low_stock=yes&is_active__exact=1&inventory__id__exact=<pk>`) sur chaque ligne de la répartition et sur la carte d'un inventaire choisi, jamais avec « Tous » ni sur un nombre nul |
| `budget/templates/budget/dashboard.html` | Partie Finances du dashboard (lecture seule) : sélecteur de période (formulaire GET, `<input type="month">`, mois précédent / suivant), mention de période invalide, bandeau d'alertes, cartes KPI, tableaux « État des comptes & Approvisionnement » (badge, part fixe par membre), « Charges fixes de la période » (statut, et pour `can_pay` un formulaire POST par charge à payer vers `pay_view`, avec `{% csrf_token %}` et la période en champ caché), « Répartition du foyer » (mention du repli ou du partage égal, reste à vivre négatif en rouge) |
| `budget/forms.py` | Formulaires de l'admin (ne font que saisir et valider) : `BankAccountForm` (champs hors modèle `initial_balance` / `initial_balance_date` avec widgets Unfold explicites, fournis ensemble ou pas du tout, `0` = vrai solde initial ; refus sous le champ si `has_opening_balance(self.instance)` devient vrai entre l'affichage et l'envoi)  ; `TransactionCreationForm` (`ModelForm` de `Transaction` : champs hors modèle `entered_amount` (> 0, message `AMOUNT_NOT_POSITIVE_MESSAGE`) et `concerned_members` (membres actifs, cases à cocher) nommés autrement que les champs du modèle pour que Django ne les recopie ni sur l'instance ni dans la table M2M ; types limités à `ENTRY_TYPES`), `TransactionDocumentForm` (`ModelForm` de `documents.Document` pour valider titre, fichier, période, étiquettes et notes avec les règles du coffre ; jamais `save()`, widgets Unfold explicites), `InternalTransferForm` (`forms.Form` : comptes actifs seulement, montant > 0 (`AMOUNT_NOT_POSITIVE_MESSAGE`), date du jour par défaut, sans période ; même compte refusé sous « Compte destination » par `TRANSFER_SAME_ACCOUNT_MESSAGE`) ; messages en constantes `*_MESSAGE` |
| `budget/services/` | `transactions.py` : helper privé `_insert` (ligne + `members.set()`, à appeler dans un `atomic()`, réutilisable par `pay_recurring_expense`) ; `ENTRY_TYPES` (types saisis à la main, public : utilisé par `TransactionCreationForm`), `create_transaction` (`INCOME` / `EXPENSE_*`, montant saisi > 0, signe appliqué), `has_opening_balance(account)` (seule définition de « a un solde initial non annulé », lue par l'admin, le formulaire et le service), `create_opening_balance` (un seul non annulé par compte, contrôlé par `has_opening_balance` dans l'`atomic()`), `create_internal_transfer` (deux jambes, `transfer_group_id`, renvoie `(débit, crédit)`), `reverse_transaction` (renvoie une liste ; toutes les jambes d'un virement), `attach_documents` (rattachement a posteriori par `tx.documents.add()`, jamais `Transaction.save()`), `attach_new_document` (dépôt par `documents.services.create_document` puis `attach_documents` dans un seul `atomic()`, transaction non enregistrée refusée avant toute écriture) ; arguments nommés, messages en constantes `*_MESSAGE`. `balances.py` (lecture seule) : `current_balance(account)` (`aggregate` + `Coalesce(Sum, ZERO)`, aucune ligne exclue : une annulée et sa contre-passation s'annulent), `with_running_balance(queryset=None)` (annotation `running_balance` par sous-requête corrélée, insensible aux filtres ajoutés ensuite), `_sum_amounts(queryset)` (somme arrondie au centime, `0.00` si vide), alerte d'approvisionnement : `AccountProvisioning` (dataclass figée : `current_balance`, `fixed_paid` en positif, `fixed_remaining`, `member_fixed_share` (membre actif → part de `fixed_total`, `0.00` compris) stockés ; `fixed_total`, `projected_balance`, `shortfall`, `has_warning` en propriétés), helper privé `_account_provisioning(account, period, prorata)` (paiements et charges lus une fois avec leurs membres, sommes en Python, parts par `analytics.fixed_share`), `account_provisioning(account, period=None)`, `provisioning_by_account(period=None)` (comptes actifs, prorata calculé une fois) ; importe `recurring.py`, `prorata.py` et `analytics.py` (jamais l'inverse). `recurring.py` : `current_period()` (mois courant à Paris), `fixed_payments(period)` (`EXPENSE_FIXED` liés à une charge, période, non annulés : seule définition de « payée »), `is_paid(re, period)`, `active_recurring_expenses(period)` (actives, dates chevauchant le mois, annotation `is_paid` par `Exists`) ; période `None` = mois courant, mal formée → `ValidationError` ; `pay_recurring_expense` (montant de remplacement > 0, date du jour et période = mois de la date par défaut, refus si non due ou déjà payée, contrôles en base dans l'`atomic()`, écriture par `_insert`) ; `prorata.py` (lecture seule, importé par `balances.py` et `analytics.py`, n'importe que `recurring.py`) : `allocate(amount, weights)` (fonction générique `[K]` : parts au centime en `ROUND_HALF_UP`, écart d'arrondi au plus gros poids, premier en cas d'égalité ; poids vides → `{}`), `active_members()` (actifs par `pk`), `concerned_members(members, household)` (membres actifs d'une ligne, sinon tout le foyer, ordre du foyer : règle commune aux revenus et dépenses), `member_incomes(period)` (revenu divisé entre ses membres concernés ; calcul en Python avec `prefetch_related`), `household_prorata(period)` → `HouseholdProrata` (dataclass figée : `period`, `source_period`, `weights` ; `is_fallback`, `is_equal_split`, `percentages` totalisant `100.00`, `split(amount)`) ; repli sur la dernière période antérieure par `_last_period_with_income`, puis poids `1`. `analytics.py` (lecture seule, importe `prorata.py` et `recurring.py`) : `fixed_share(amount, members, prorata)` (prorata restreint aux membres concernés, parts égales si aucun poids), `variable_share(amount, members, household)`, `household_breakdown(period)` → `HouseholdBreakdown` (dataclass figée : totaux positifs `income_total`, `fixed_paid` = toutes les `EXPENSE_FIXED` non annulées, `fixed_remaining`, `fixed_total`, `variable_total`, `prorata`, `members` : tuple de `MemberBreakdown` avec `income` de la période, `prorata` en %, parts, `remaining_to_live`) ; répartition dépense par dépense, sommes en Python sur des colonnes |
| `budget/tests/` | `test_admin_dashboard.py` (client de test : `euros` en `SimpleTestCase`, base vide, chiffres de la période, repli du prorata, période invalide, tableau de bord par défaut sans permission ; `assertTemplateUsed` sur `budget/dashboard.html` ; `DashboardPayButtonTests` : bouton sur les seules charges à payer, POST → paiement sur la période et retour sur elle, double pointage et charge non due refusés en message, GET en 405, 403 et bouton caché sans `add_transaction`, jeton CSRF exigé par `Client(enforce_csrf_checks=True)`), `test_dashboard.py` (contexte par `RequestFactory` : période par défaut, valide, mal formée, `shift_period` ; base vide, alertes et parts par membre, totaux courant / épargne des comptes actifs, charges et statut, `{}` sans permission, `can_pay`), `test_admin_internal_transfers.py` (client de test : comptes actifs seuls proposés, POST valide → deux jambes, même compte / montant nul ou négatif / compte inactif refusés sans écriture, 403 sans `add_transaction` ; `SidebarTransferEntryTests` : groupes du menu, entrée du virement seule active sur sa page, cachée sans `add_transaction`, lue dans `response.context["sidebar_navigation"]`), `test_admin_transactions.py` (client de test ; `ChangelistMixin.listed(**params)` partagé, sans méthode `test_*` ; pages, détail en lecture seule, modification et suppression en 403, solde juste avec un filtre de période, filtre « annulée », recherche  ; `TransactionAddTests` : types proposés, signe appliqué, période déduite ou saisie, membres, refus sans écriture, historique pointant la ligne créée ; `TransactionReverseActionTests` : contre-passation par l'action, virement à deux jambes cochées annulé une fois sans fausse erreur, refus non bloquants, action refusée sans `add_transaction` ; `TransactionDocumentsColumnTests` (`TemporaryMediaTestCase`) : liens de la colonne, filtre avec / sans justificatif, ligne à deux justificatifs listée une fois ; `TransactionAttachDocumentTests` : lien dans la colonne, page pré-remplie, dépôt et rattachement, extension refusée sous le champ, 403 et lien caché sans `add_document`), `test_admin_recurring_expenses.py` (client de test : pages, action de pointage, charge déjà payée ou non due signalée, badges, action absente sans `add_transaction` ; messages relus par `get_messages(response.wsgi_request)`), `test_admin_reference_data.py` (client de test : pages, ajout d'un membre, `user` verrouillé, recherche par prénom ; comptes : solde et montant à approvisionner affichés, « OK » à l'égalité, création avec solde initial négatif / nul / absent, montant sans date refusé ; en modification : champs présents tant qu'aucun solde initial non annulé (y compris après contre-passation), absents sinon, solde enregistré depuis la page de modification, refus par `BankAccountForm` d'un solde enregistré entre-temps), `factories.py` (`make_member`, `make_account`, `make_transaction`, `make_recurring_expense` : 600,00, catégorie partagée par `get_or_create`, membres optionnels), `test_database.py` (clés étrangères actives), `test_reference_models.py` (`__str__`, validations, contraintes en base), `test_transaction_immutability.py` (axe 1, y compris les membres), `test_transaction_model.py` (période, signes, contre-passation), `test_transaction_documents.py` (axe 6, `TemporaryMediaTestCase` : aucun `UPDATE` au rattachement, retrait et suppression refusés, liens des membres et comptes libres ; `AttachNewDocumentTests` : document créé et lié sans toucher la ligne, rien d'écrit si refusé), `test_transaction_services.py` (`create_transaction`, `reverse_transaction`, `create_opening_balance` dont annulé puis recréé), `test_balances.py` (axe 2 : `current_balance`, solde progressif avec opération antidatée, liste filtrée, contre-passation ; `assertCents` compare type et texte), `test_internal_transfers.py` (axe 3 ; soldes par `current_balance`, `household_breakdown` identique avant et après un virement et sa contre-passation), `test_recurring_expenses.py` (axe 4, pointage : charge due comparée au mois, `is_paid`, double pointage, nouveau pointage après contre-passation, charge non due refusée), `test_analytics.py` (axe 5, répartition : `fixed_share`, `variable_share`, période complète, repli, partage égal, membre inactif, base vide ; `assertMember`, `assertSharesAddUp`), `test_prorata.py` (axe 5 : `allocate` en `SimpleTestCase`, revenus par membre, revenu partagé, sans membre, membre inactif, exclusions, repli, partage égal ; `assertShares` compare par identifiant et en texte), `test_provisioning.py` (axe 4, alertes : `shortfall` exact, égalité sans alerte, montant de remplacement, contre-passation, période, autre compte, `EXPENSE_FIXED` sans charge ignorée ; `assertFigures` compare chaque chiffre en texte ; `MemberFixedShareTests` : `member_fixed_share` au prorata, paiement de remplacement, charge d'un seul membre ou sans membre, contre-passation, repli puis partage égal, compte sans charge ; `assertMemberShares` vérifie aussi que la somme égale `fixed_total`) |
| `inventory/models.py` | Catalogue : `Inventory`, `ItemCategory`, `ItemCondition` (`TextChoices` au niveau du module), `InventoryItem` (`inventory` et `category` en `PROTECT` ; `bin_code` normalisé dans `clean()` et `save()` ; `CHECK` `quantity >= 0` et `min_stock_alert >= 0` ; propriétés `is_low_stock`, `full_location`, `cabinet_code`), `item_photo_path` (slug de l'inventaire revalidé) ; migration `0001_initial`. `InventoryItem.is_active` (filtré par `search_inventory` seulement), `MovementReason` (`TextChoices` au niveau du module), `StockMovement` (`item` en `PROTECT`, `performed_by` en `SET_NULL`, `CHECK` `delta != 0`, tri `-created_at, -id`) ; migration `0002_stock_movements`. Rien dans le modèle n'empêche d'écrire `quantity` directement : toujours passer par `services/stock.py` |
| `inventory/admin.py` | `InventoryAdmin`, `ItemCategoryAdmin` (slug pré-rempli, recherche, filtre « actif »), `InventoryItemAdmin` (badges code de bac et « Stock bas », `LowStockFilter` : règle de `is_low_stock` en SQL, articles inactifs compris ; `quantity` saisie à l'ajout puis en lecture seule ; `save_model` appelle `create_item` à l'ajout puis recopie l'article créé dans `obj`, `documents` étant rattachés ensuite par `save_related` ; page « Ajuster le stock » ajoutée par `get_urls()` en tête (`<id>/adjust-stock/`, nom `admin:inventory_inventoryitem_adjust_stock`) : `adjust_stock_view` (403 sans `has_change_permission`, erreur du service par `form.add_error(None, error.messages)`, gabarit `inventory/templates/admin/inventory/inventoryitem/adjust_stock.html`), lien dans la liste (`get_list_display`) et sur la fiche (`get_fields`) selon la permission ; actions `remove_one_unit` / `add_one_unit` (`permissions=["change"]`) ; `get_deleted_objects` retire de `perms_needed` les mouvements protecteurs, sinon la page de suppression accuse un droit manquant au lieu de `PROTECT`), `StockMovementInline` (page de modification seulement) et `StockMovementAdmin`, en lecture seule par `ReadOnlyMovementMixin` |
| `inventory/forms.py` | `StockOperation` (entrée, sortie, comptage ; jamais enregistré), `StockAdjustmentForm` (`forms.Form` : quantité sans signe, `0` accepté pour un comptage seulement) |
| `inventory/services/` | `locations.py` : `normalize_bin_code` (espace intérieure refusée, `BIN_CODE_FORMAT_MESSAGE`) ; n'importe aucun modèle, car `inventory/models.py` l'importe ; `stock.py`, seul chemin pour changer une quantité : `adjust_stock` (article relu en base dans l'`atomic()`, mouvement validé par `full_clean()`), `set_stock` (comptage : écart calculé sur la quantité en base, motif `ADJUSTMENT`, quantité inchangée refusée), `InsufficientStockError` (hérite de `ValidationError`), `create_item` (article créé vide, puis mouvement `INITIAL` si `quantity > 0`) ; `queries.py` (lecture seule) : `search_inventory` (filtres cumulables, articles actifs des inventaires actifs, préfixe de bac par segments entiers, valeur inconnue → résultat vide, tri `name, pk`) ; `dashboard.py` (lecture seule, assemblé par `config/dashboard.py`) : `dashboard_inventory(raw, inventories)` → `(inventaire ou None, refusé)` (`all`, vide ou absent → tous ; slug inconnu ou inactif → tous et refusé), `InventoryRow`, `InventoryDashboard` (dataclass figée : `inventories` actifs, `selected_inventory`, `invalid_inventory`, `rows` (un par inventaire actif ou le seul choisi, vide compris), `salvaged_count`, `low_stock_items`, `can_view_movements`, `movements_last_7_days` (`None` sans droit), `recent_movements` (15) ; propriétés `selected_slug`, `in_stock_count`, `low_stock_count`), `get_inventory_dashboard_context(request)` → `{"inventory_dashboard": ...}` ou `{}` sans `view` / `change` de `inventoryitem` ; articles toujours lus par `search_inventory` (comptes groupés par inventaire, nombre de requêtes fixe) ; mouvements des inventaires actifs, articles désactivés compris, non requêtés sans `view` / `change` de `stockmovement` ; `services/__init__.py` reste vide, sinon import circulaire avec `models.py` |
| `inventory/tests/` | `factories.py` (`make_inventory`, `make_category` partagés par `get_or_create`, `make_item`), `test_locations.py` (`SimpleTestCase` : codes acceptés et refusés), `test_models.py` (valeurs par défaut, `PROTECT`, code de bac, stock bas, contraintes en base, photo en `TemporaryMediaTestCase`), `test_admin_stock.py` (client de test : page « Ajuster le stock », actions d'une unité, historique sur la fiche, liste des mouvements ; `StockAdminMixin` sans méthode `test_*`), `test_stock.py` (`adjust_stock`, `set_stock`, `StockMovement`, `create_item` ; `make_item` crée un article sans mouvement), `test_queries.py` (`search_inventory` : chaque filtre seul puis cumulé, exclusions, stock bas comparé à `is_low_stock`), `test_dashboard.py` (contexte par `RequestFactory` : base vide, chaque chiffre sur un jeu à inventaire inactif / article inactif / article à 0 / stock bas, `?inventory=`, mouvement de plus de 7 jours, limite de 15, permissions (aucune requête sur `inventory_stockmovement` sans droit), nombre de requêtes constant ; `make_movement(days_ago=)` antidate par `update()`), `test_admin_dashboard.py` (client de test : onglets selon les permissions, repli de `?tab=`, liens d'onglet gardant `period` / `inventory`, seule la partie active rendue, section Inventaire, mouvements cachés sans droit ; liens « Stock bas » suivis jusqu'à la liste de l'admin (`cl.result_list`) ; nombre de requêtes constant ; `InventoryDataMixin` sans méthode `test_*`), `test_admin.py` (client de test : pages, ajout et mouvement `INITIAL`, refus sans écriture, photo, quantité verrouillée, recherche, filtre et badge, nombre de requêtes constant, suppression refusée, menu) |
| `projects/models.py` | `ProjectCategory` (nom unique, `is_active`), `ProjectStatus` / `ProjectRole` (`TextChoices` au niveau du module), `Project` (`slug` unique saisi par l'appelant, `category` en `PROTECT`, `budget_limit` nullable, `>= 0` par `MinValueValidator` et `CheckConstraint` `project_budget_limit_not_negative` (`BUDGET_LIMIT_NEGATIVE_MESSAGE`), `documents` M2M `related_name="projects"`), `ProjectMembership` (`project` en `CASCADE`, `user` en `PROTECT`, rôle par défaut `EDITOR`, `UniqueConstraint` `projects_membership_unique_user` avec message français) ; migration `0001_initial`. `TaskStatus`, `TaskPriority`, `EnergyLevel`, `DurationBucket` (valeurs `15M`… , membres `MIN_15`…) au niveau du module, `Task` (`project` en `CASCADE` `"tasks"`, `assignee` en `SET_NULL` `"assigned_tasks"`, `documents` M2M `"tasks"`, tri `["pk"]` ; `save()` pose `completed_at` à `timezone.now()` au passage à `DONE`, le garde tant que `DONE`, le vide sinon (un `QuerySet.update()` contourne la règle) ; `clean()` refuse sous `assignee` un non-membre (`ASSIGNEE_NOT_MEMBER_MESSAGE`), testé sur les identifiants ; `save()` n'appelle pas `full_clean()`) ; migration `0002_task_alter_project_budget_limit_and_more`. Journal : `SessionLog` (`"session_logs"`, `author` en `PROTECT`, `date` par défaut `timezone.localdate`, `duration_minutes` `NULL` ou `>= 1` par `MinValueValidator` et `CheckConstraint` `sessionlog_duration_minutes_positive` (`DURATION_NOT_POSITIVE_MESSAGE`), tri `["-date", "-pk"]`, `__str__` « projet — date ISO »), `DecisionStatus` + `ProjectDecision` (`"decisions"`, `author` en `PROTECT`, défaut `ACCEPTED`, tri `["pk"]`), `LinkType` (modèle référentiel comme `ProjectCategory` : nom unique, `is_active`, tri par nom, sans valeur pré-remplie), `ExternalLink` (`"external_links"`, `task` en `SET_NULL` `"external_links"`, `link_type` facultatif en `PROTECT` `"external_links"` (vide = non classé), `created_by` en `PROTECT`, tri `["pk"]` ; `clean()` refuse sous `task` une tâche d'un autre projet par `TASK_OTHER_PROJECT_MESSAGE`, à réutiliser par `SupplyItem`, testé sur les identifiants) ; aucun contrôle d'adhésion des auteurs ; migration `0003_linktype_externallink_projectdecision_sessionlog`. Fournitures : `SupplyStatus` (`TO_BUY`, `ORDERED`, `RECEIVED`, `TAKEN_FROM_STOCK`), `SupplyItem` (`project` en `CASCADE` `"supplies"`, `task` en `SET_NULL` `"supplies"`, `inventory_item` = `ForeignKey("inventory.InventoryItem")` en chaîne, `SET_NULL` `"project_supplies"` ; `quantity` défaut `1.00`, `> 0` par validateur et `CHECK` `supplyitem_quantity_positive` (`QUANTITY_NOT_POSITIVE_MESSAGE`) ; prix estimé / réel `NULL` ou `>= 0` (`UNIT_PRICE_NEGATIVE_MESSAGE`, deux `CHECK`) ; tri `["pk"]` ; `clean()` = règle de tâche d'`ExternalLink` ; ne remplit rien lui-même) ; migration `0004_supplyitem`  ; droits par projet dans `projects/permissions.py` |
| `projects/admin.py` | Chaque droit = permission Django du modèle **ET** rôle (`projects/permissions.py`) ; sans objet (liste, menu), la permission Django seule. `ProjectCategoryAdmin`, `LinkTypeAdmin` (recherche par nom, filtre `is_active`). `ProjectAdmin` : `get_queryset` = `get_accessible_projects` annoté `open_tasks` (`Count("tasks", filter=~Q(status=DONE))`, une requête ; projet hors `QuerySet` → redirection « n'existe pas » vers l'accueil), colonnes nom, catégorie, badge de statut, `next_action`, tâches ouvertes, « Budget fournitures » (`prefetch_related("supplies")` : une requête fixe de plus, somme des `line_total` en Python, jamais d'annotation SQL ni `project_supply_totals` par ligne ; badge `total / budget_limit`, rouge si strictement dépassé, total seul en gris sans budget ; montants par `format_euros` de `projects/formatting.py`, car `budget` n'y est jamais importé) ; `has_view/change/delete_permission(obj)` = `super()` et `can_view` / `can_edit` / `can_delete_project`, `has_add_permission` = Django seul ; `get_deleted_objects` et `delete_queryset` lèvent `PermissionDenied` dès qu'un projet coché n'est pas supprimable (`delete_selected` ne passe pas d'objet) ; `save_model` appelle `create_project` à l'ajout puis recopie dans `obj` (documents par `save_related`) ; `ProjectMembershipInline` (modification seulement ; `add/change/delete` = permission de `projectmembership` et `can_manage_members`, `view` = `view`/`change` et `can_view_project` ; `user` désactivé sur une ligne existante par `ProjectMembershipForm`) ; `save_formset` des adhésions : `formset.save(commit=False)` puis ajouts par `full_clean()` + `save()`, changements par `change_member_role` (promotions en `OWNER` d'abord), retraits par `remove_member`, refus en message d'erreur ligne par ligne, listes du formset réduites à ce qui est écrit (historique). `ExternalLinkInline` (modification seulement ; `add/change/delete` = permission d'`externallink` et `can_edit_project`, `view` = `view`/`change` et `can_view_project` ; `task` limité aux tâches du projet par `get_formset`) ; `save_formset` des liens pose `created_by` sur les nouvelles lignes. Objets rattachés : `ProjectChildAdminMixin` (avant `ModelAdmin` dans les bases ; `get_queryset` filtré par `project__in=get_accessible_projects` (sous-requête) ; `has_view` = `can_view_project(obj.project)`, `has_change` / `has_delete` = `can_edit_project(obj.project)`, `has_add` = Django seul ; `formfield_for_foreignkey` : `project` limité à `get_editable_projects` ; `get_readonly_fields` : `project` en lecture seule dès que l'objet existe (un objet ne change jamais de projet, valeur postée ignorée) ; `get_deleted_objects` / `delete_queryset` → `PermissionDenied` dès qu'un objet coché n'est pas modifiable, rôle lu une fois par projet). `TaskAdmin` (badge de statut `TASK_STATUS_BADGES`, filtres `project` et `assignee` en `RelatedOnlyFieldListFilter` (le filtre par défaut liste tous les projets), documents en autocomplétion, `completed_at` en lecture seule, actions `mark_done` / `mark_in_progress` / `mark_waiting` (`permissions=["change"]`) : `save(update_fields=...)` tâche par tâche, tâches d'un projet non modifiable ignorées avec un avertissement), `SessionLogAdmin` (ajout par `log_session` dans `save_model`, `next_step` = champ du modèle, recopié dans `next_action` à l'ajout seulement ; `author` en lecture seule), `ProjectDecisionAdmin` (`author` posé à l'ajout), `ExternalLinkAdmin` (`created_by` posé à l'ajout ; `task` limité aux tâches des projets modifiables, `ExternalLink.clean()` sous `task`). Fournitures : `SupplyItemCreationForm` (page d'ajout : `project` et `name` non requis, donc exclus de la validation du modèle s'ils sont vides ; `create_supply` appelé **à la fin de la validation** (`_post_clean`), pas dans `save_model`, pour afficher son `ValidationError` sous le champ (ou au-dessus si le champ est absent) sans rien écrire ; `save()` renvoie la fourniture créée), `SupplyItemAdmin` (colonnes nom, projet, quantité + unité, badge `SUPPLY_STATUS_BADGES`, stock de l'article (`list_select_related`), fournisseur en lien `target="_blank"` si `supplier_url`, total `line_total` ; filtres `project` en `RelatedOnlyFieldListFilter` et statut ; `inventory_item` en autocomplétion, `task` limité aux tâches des projets modifiables ; `get_form` retire `TAKEN_FROM_STOCK` des choix ; `get_readonly_fields` fige `status` et `inventory_item` d'une fourniture prélevée, `quantity` reste modifiable ; `save_model` n'écrit qu'en modification ; `_editable_rows` : lignes d'un projet non modifiable ignorées avec avertissement, rôle lu une fois par projet ; action `consume_from_inventory` (`permissions=["consume"]`, `has_consume_permission` = `change_supplyitem` et `inventory.change_inventoryitem`) par `consume_supply_from_inventory`, refus en message d'erreur ligne par ligne ; `mark_ordered` / `mark_received` (`permissions=["change"]`, `save(update_fields=["status", "updated_at"])`, lignes prélevées ignorées avec avertissement)) ; n'importe ni `inventory` ni `budget` |
| `projects/services/projects.py` | `create_project(*, created_by, **fields)` (`full_clean()` puis adhésion `OWNER` du créateur dans un `atomic()` ; `documents` refusé par `TypeError`), `change_member_role(*, membership, role)`, `remove_member(*, membership)` : adhésion relue par sa clé et `OWNER` restants comptés en base dans l'`atomic()` (instance périmée sans effet), dernier `OWNER` ni rétrogradé ni retiré ; `remove_member` vide ensuite (même `atomic()`, `QuerySet.update(assignee=None)`) le responsable des tâches **de ce projet** confiées au membre retiré (point ouvert n° 3) ; aucun contrôle de droits ; la protection ne vit que là (un inline d'admin la contournerait) ; `services/__init__.py` vide |
| `projects/services/sessions.py` | `log_session(*, project, author, summary, next_step="", **fields)` : `full_clean()` puis création du `SessionLog`, puis si `next_step` non vide `project.next_action` recopiée et `save(update_fields=["next_action", "updated_at"])` sur l'instance reçue (non relue : aucune autre colonne réécrite), le tout dans un `atomic()` ; aucun contrôle de droits |
| `projects/services/supplies.py` | Seul module de `projects` qui importe `inventory` (`MovementReason`, `adjust_stock`). `create_supply(**fields)`, seul chemin de création d'une fourniture : `status` = `TAKEN_FROM_STOCK` refusé sous `status` (`TAKEN_FROM_STOCK_RESERVED_MESSAGE`) avant toute écriture ; dans un `atomic()`, `project` déduit de `task` s'il est absent ou `None`, `name` recopié de `inventory_item.name` s'il est absent ou `""`, valeur donnée jamais remplacée, puis `full_clean()` et `save()` ; `consume_supply_from_inventory(supply_item_id, user)`, seul chemin vers `TAKEN_FROM_STOCK` : dans un `atomic()`, fourniture relue par son identifiant (absente → `SUPPLY_NOT_FOUND_MESSAGE`, sans article → `SUPPLY_WITHOUT_ITEM_MESSAGE`, déjà prélevée → `SUPPLY_ALREADY_TAKEN_MESSAGE`), `adjust_stock(delta=-quantity, PROJECT_USE, performed_by=user, reference_note="Projet : <nom>")` (`InsufficientStockError` remonte telle quelle, rien d'écrit), puis statut par `save(update_fields=["status", "updated_at"])` ; article inactif prélevable ; `effective_unit_price` (réel, sinon estimé, sinon `0.00`), `line_total` (arrondi au centime en `ROUND_HALF_UP`), `project_supply_totals(project)` → `SupplyTotals` (dataclass figée : `total_to_buy`, `total_ordered`, `total_acquired` (`RECEIVED` + `TAKEN_FROM_STOCK`), `grand_total`, `budget_limit` ; propriétés `budget_remaining` (négatif si dépassé) et `is_over_budget` (strict), `None` sans budget) ; une requête, sommes en Python ; aucun contrôle de droits |
| `projects/formatting.py`, `projects/templatetags/` | `format_euros(amount)` (`1 234,50 €`, espace insécable ; règle de `budget/formatting.py`, que `projects` n'importe pas), utilisé par `projects/admin.py` et, comme filtre `euros` (`{% load projects_format %}`), par le gabarit du dashboard ; `projects_dashboard.py` : balises `duration_choices` / `energy_choices` (choix des `TextChoices` pour les `<select>` des filtres), filtre `filter_labels` (noms français des filtres refusés, table `FILTER_LABELS`) ; aucun filtre n'importe `projects/admin.py` |
| `projects/templates/projects/dashboard.html` | Partie Projets du dashboard (lecture seule) : cartes des projets actifs (lien vers la fiche, catégorie, `next_action`, progression, dernière séance, total des fournitures / budget ou badge « Budget dépassé », badge « À acheter » ; chaque chiffre à `None` omis), « Que faire maintenant ? » (formulaire GET : champ caché `tab=projects`, `<select>` `duration` / `energy` « Toutes… » + choix, case `mine=1`, valeurs présélectionnées ; avertissement des filtres refusés, nommés en français par `filter_labels`), « Courses & fournitures à acheter » (badge « Déjà en stock » / « Stock insuffisant », tiret sans article), « En attente » (motif) ; bloc à `None` non rendu, bloc vide → mention « Rien à … » ; textes composés par `add` depuis des chaînes (voir « Pièges rencontrés ») |
| `projects/services/dashboard.py` | Partie Projets du dashboard (lecture seule, assemblée par `config/dashboard.py`) ; n'importe ni `budget` ni `inventory` (stock lu par la relation `inventory_item`). `dashboard_filters(GET)` → `TaskFilters` (`duration`, `energy`, `mine` (`1` seulement) ; vide → aucun filtre, valeur inconnue → ignorée et nommée dans `invalid`) ; `ProjectCard` (`project`, `last_session_date`, `done_tasks` / `total_tasks`, `supply_total` (somme des `line_total`), `to_buy_count` ; propriété `is_over_budget`, stricte, `None` sans budget), `SupplyToBuyRow` (`supply`, `in_stock` : article actif et `quantity >= supply.quantity`, `None` sans article), `ProjectsDashboard` (dataclass figée : `filters`, `can_view_tasks` / `can_view_supplies` / `can_view_sessions`, `active_projects`, `next_tasks` (15, rang `PRIORITY_RANK` par `Case` / `When` puis `due_date` vides en dernier puis `pk`), `supplies_to_buy`, `waiting_tasks` ; propriété `invalid_filters`) ; `get_projects_dashboard_context(request)` → `{"projects_dashboard": ...}` ou `{}` sans `view` / `change` de `project` ; projets `ACTIVE` de `get_accessible_projects` ; sans `view` / `change` de `task`, `supplyitem` ou `sessionlog`, blocs et champs de carte concernés à `None` et table jamais requêtée (annotations et `Prefetch` ajoutés selon la permission) ; quatre requêtes fixes (projets annotés `Count` + sous-requête de dernière séance, fournitures préchargées avec leur article, dont `supplies_to_buy` est tiré en Python, deux listes de tâches) |
| `projects/permissions.py` | Droits par projet, **rôles seulement** (ni permission Django ni `is_staff` : l'admin du ticket 015 combine « permission Django ET rôle ») ; ordre commun : inactif (dont `AnonymousUser`) → aucun accès sans requête, superuser → accès complet sans requête, puis rôle lu en base ; `get_role` (rôle réel, superuser ignoré, une requête, jamais en cache), `can_view_project` (tout rôle), `can_edit_project` (`OWNER` / `EDITOR`), `can_manage_members` et `can_delete_project` (`OWNER`, fonctions distinctes) ; `get_accessible_projects` / `get_editable_projects` : `QuerySet` paresseux (`none()` / `all()`), utilisateur et rôle dans **un seul** `filter()` (deux `filter()` chaînés sur `memberships` = deux jointures indépendantes), sans `distinct()` (unicité projet + utilisateur) ; lecture seule |
| `projects/tests/` | `factories.py` (`make_user(username, **fields)` : `is_active`, `is_superuser`… à la création seulement, `make_category` et `make_link_type` par `get_or_create`, `make_project` sans membre, `make_membership` directe, `make_task` par `save()` sans `full_clean()`, `make_supply` directe sans le service (seul moyen de poser `TAKEN_FROM_STOCK` en test), `make_inventory_item(name, quantity=0.00, **fields)` par `inventory.services.stock.create_item` (mouvement `INITIAL` cohérent avec le stock ; inventaire et catégorie par `inventory.tests.factories`)), `test_supplies.py` (`SupplyItem` : défauts, libellés, tri, `CASCADE` / `SET_NULL`, montants refusés par `full_clean()` et en base, `clean()` ; `create_supply` : déductions, valeurs gardées, projet contradictoire, rien d'écrit, `TAKEN_FROM_STOCK` refusé, trois autres statuts acceptés ; `ConsumeSupplyFromInventoryTests` : stock, mouvement `PROJECT_USE` et statut, `0.50`, stock à `0`, stock insuffisant / sans article / déjà prélevée / inconnue → rien d'écrit, instance périmée, quantité relue en base, article inactif, sans utilisateur ; `effective_unit_price`, `line_total`, totaux, budget restant positif / nul / négatif, sans budget, une requête ; `AmountAssertions` compare en `str()`), `test_tasks.py` (défauts, libellés, tri, `CASCADE` / `SET_NULL`, documents en `TemporaryMediaTestCase` ; `completed_at` sous horloge figée par `mock.patch("django.utils.timezone.now")` ; `full_clean()` du responsable : non-membre, chaque rôle, vide, membre d'un autre projet, tâche sans projet), `test_models.py` (défauts, libellés, unicités, `full_clean()` du doublon, `CASCADE` / `PROTECT` (dont utilisateur membre non supprimable), `budget_limit` (`-0.01` refusé par `full_clean()` et en base, `0.00` et `NULL` acceptés), garde d'imports vers `budget` par l'expression `^\s*(from|import)\s+budget\b` en `re.MULTILINE` (`inventory` autorisé depuis le ticket 014), mention en docstring ignorée), `test_projects.py` (`create_project` : `OWNER`, rien d'écrit si invalide, documents ensuite en `TemporaryMediaTestCase` ; `MembershipServiceTestCase` sans `test_*` : dernier `OWNER`, deux `OWNER`, instances périmées, adhésion supprimée, responsable vidé des seules tâches du projet, retrait refusé sans tâche touchée), `test_admin.py` (client de test ; `ProjectAdminMixin` sans `test_*` : projet A (`OWNER` / `EDITOR` / `VIEWER`) et B ; liste par rôle, non-membre vide, superuser, tâches ouvertes, nombre de requêtes constant ; accès : redirection sans le nom, `VIEWER` en lecture (POST 403), `EDITOR` modifie mais ne supprime pas (page et `delete_selected`, même avec `delete_project`), `OWNER` supprime, `OWNER` sans `change_project` refusé ; ajout (`OWNER`, refus sans écriture, documents) ; inline des adhésions : droits par rôle et permission, `user` verrouillé, dernier `OWNER` refusé en message sans bloquer les autres lignes, passation en un envoi, retrait vidant le responsable, ajout et doublon ; référentiels ; groupe du menu, huit entrées), `test_admin_children.py` (client de test ; `ChildAdminMixin` sans `test_*` : un objet de chaque modèle rattaché dans A et B par `make_children` ; listes par rôle, non-membre vide, superuser, filtre `project` sans nom de B, redirection sans nom, nombre de requêtes constant ; `VIEWER` en lecture (POST et suppression en 403), `EDITOR` supprime (page et `delete_selected`), `delete_selected` mêlant un objet en lecture seule refusé, choix `project` limités ; tâches : ajout, responsable non membre sous `assignee`, actions de statut et `completed_at`, tâches ignorées avec avertissement, actions absentes sans `change_task` ; séances par `log_session` et `next_action` ; décisions et liens : auteur posé, choix `task` limités, tâche d'un autre projet sous `task` ; inline des liens : droits par rôle, tâches du projet, ajout et suppression ; `CHILD_MODELS` comprend `supplyitem` ; `FrozenProjectTests` : `project` absent du formulaire de chaque page de modification, présent à l'ajout, POST vers un autre projet modifiable sans effet), `test_admin_supplies.py` (client de test ; `SupplyAdminMixin` sans `test_*`, `with_inventory_perms` ajoute des permissions d'`inventory` à un utilisateur de `staff()` ; ajout sans projet ni nom, valeurs données gardées, ni projet ni tâche / ni nom ni article → erreur sans écriture, choix `task`, `TAKEN_FROM_STOCK` absent des choix ; fourniture prélevée : `status` et `inventory_item` figés, `quantity` modifiable ; prélèvement : stock, mouvement `PROJECT_USE`, refus non bloquants, projet en lecture seule, action absente sans l'une des deux permissions ; « Commandé » / « Reçu » ; colonnes ; nombre de requêtes constant ; menu ; messages non suivis d'une redirection : une page lue entre deux actions les consomme), `test_admin.py` : aussi `SupplyBudgetColumnTests` (sans budget, sans fourniture, égalité non dépassée, dépassement, arrondi par ligne comparé en texte), `test_permissions.py` (matrice `OWNER` / `EDITOR` / `VIEWER` / non-membre / superuser / `OWNER` inactif / anonyme sur deux projets, piège des jointures, superuser inactif, rôle relu après `change_member_role`, nombre de requêtes : `QuerySet` paresseux puis une requête avec 1 et 3 projets, `can_*` en une requête, aucune pour superuser / inactif), `test_journal.py` (`SessionLog`, `ProjectDecision`, `ExternalLink` : défauts, libellés, `__str__`, tris, `CASCADE` / `PROTECT` / `SET_NULL`, `duration_minutes` (`0` refusé par `full_clean()` et en base, `1` et vide acceptés ; défaut de `date` vérifié par `assertIs(..., timezone.localdate)` : le champ garde la fonction, un `mock.patch` du module ne l'atteint pas), `ExternalLink.clean()` : tâche d'un autre projet, du projet, vide, lien sans projet ; `link_type` vide par défaut, posé, `PROTECT` ; `LinkTypeTests` : défauts, tri par nom, nom unique, type libre supprimable), `test_dashboard.py` (contexte par `RequestFactory` : `{}` sans permission, base vide, non-membre / superuser / projets non `ACTIVE`, chiffres des cartes (montants en `str()`, arrondi par ligne, dépassement strict), tri des priorités et limite, filtres seuls, cumulés, vides, inconnus, `in_stock`, permissions par bloc vérifiées par absence du nom de table dans `CaptureQueriesContext`, `change` sans `view`, nombre de requêtes constant avec 1 et 3 projets, attributs lus par un gabarit compris), `test_admin_dashboard.py` (client de test, onglet Projets : présent avec `view_project` ou `change_project`, absent sinon, seule partie rendue avec `?tab=projects`, liens d'onglet gardant `duration` / `energy` / `mine` ; quatre blocs et cartes (badge budget, total sans budget, stock insuffisant), blocs et chiffres masqués par permission, non-membre sans aucun nom ; filtres présélectionnés, choix tirés des `TextChoices`, valeur inconnue signalée et ignorée ; nombre de requêtes constant avec 1 et 3 projets), `test_sessions.py` (`log_session` : champs supplémentaires, `next_action` en base et sur l'instance, inchangée sans `next_step`, instance périmée sans réécriture, résumé vide ou durée nulle → rien d'écrit) |
| `db.sqlite3` (+ `-wal`, `-shm`), `media/` | Base et fichiers de développement, ignorés par Git |

## Ordre de développement

La V1 est terminée (`ROADMAP.md`). L'ordre est désormais celui des tickets de
`docs/ROADMAP.md` : `inventory`, puis `projects`.

## Décisions et pièges à respecter dès le socle

Les décisions de conception sont dans `docs/SPEC.md` et `docs/ARCHITECTURE_MASTER.md`. Ne sont
notés ici que les points d'implémentation transverses :

- **Graphe de dépendances des apps, sans cycle** : `accounts` → `documents` → `budget` /
  `inventory` → `projects` (détail : `docs/ARCHITECTURE_MASTER.md` section 3). Une app
  n'importe jamais une app de même niveau ou de niveau supérieur (`documents` ne connaît pas
  `budget` ; `budget` et `inventory` ne s'importent pas). Vérifier par grep des imports
  avant d'en ajouter un.
- **`common/`** est sous toutes les apps dans le graphe : importable par chacune, il
  n'importe jamais une app et ne contient ni modèle ni migration. Un validateur partagé y
  garde exactement sa valeur (expression, message) : une migration sérialise un
  `RegexValidator` par valeur, pas par chemin d'import.
- **Aucune écriture sur le modèle d'une autre app** (`.save()`, `.update()`, `.delete()`,
  `objects.create()`) : passer par une fonction publique de `<app>/services/`, dans
  `transaction.atomic()`.
- **`documents` est agnostique** : ni `document_type`, ni clé étrangère vers une app métier,
  ni `GenericForeignKey`. Le lien est un `ManyToManyField("documents.Document")` déclaré
  par le modèle consommateur ; le classement passe par `DocumentTag`.
- **Fichiers** : chaque app écrit dans son sous-dossier de `MEDIA_ROOT` (`documents/...`,
  `inventory/...`).

- **Modèle utilisateur personnalisé** : `accounts.User(AbstractUser)` sans champ ajouté, et
  `AUTH_USER_MODEL = "accounts.User"` déclaré **avant la toute première migration** (en
  changer après coup sur une base existante est très coûteux). Aucune donnée métier dans
  `User` : elles vont dans `budget.HouseholdMember`. Toujours référencer l'utilisateur par
  `settings.AUTH_USER_MODEL` ou `get_user_model()`, jamais par `django.contrib.auth.models.User`.
- **Grand livre immuable** : aucune écriture de solde hors de `Transaction`, aucune
  modification ni suppression d'une `Transaction` existante, par aucun chemin (méthode
  d'instance, `QuerySet`, admin, `on_delete` d'un autre modèle, table de liaison M2M). Toute
  correction passe par `reverse_transaction()`. Avant d'ajouter une clé étrangère vers ou
  depuis `Transaction`, vérifier ce que son `on_delete` ferait au grand livre.
- **Logique métier uniquement dans `budget/services/`** : l'admin, le dashboard et les
  formulaires appellent les services, ne créent jamais de `Transaction` eux-mêmes. Les
  opérations à plusieurs écritures (virement, contre-passation, pointage) sont dans
  `transaction.atomic()`.
- **Argent** : `DecimalField(max_digits=10, decimal_places=2)` et `decimal.Decimal`
  arrondi en `ROUND_HALF_UP` ; jamais de `float`, y compris dans les littéraux de tests
  (`Decimal("12.34")`, pas `Decimal(12.34)`) et les agrégats (`Coalesce(Sum(...),
  Decimal("0.00"))`).
- **Périodes** au format `YYYY-MM` (chaîne), validées ; la période d'une transaction peut
  différer du mois de sa `date`.
- **Unfold** doit précéder `django.contrib.admin` dans `INSTALLED_APPS`.
- **SQLite** : mode WAL et `foreign_keys` activés à la connexion ; base et `media/` hors de
  l'image Docker, dans des volumes.
- **Aucune donnée personnelle** dans le dépôt : pas de commande de seed, pas de fixture
  réelle ; données fictives uniquement dans les tests. `.env`, la base et `media/` ignorés
  par Git (vérifier avec `git check-ignore`).
- **Secrets et réglages** en variables d'environnement, jamais dans le code.

## Conventions de code

- **Python** : annotations de type partout ; docstrings qui expliquent le *pourquoi* ;
  `logging` (loggers nommés), jamais de `print` ; formatage paresseux
  (`logger.info("... %s", x)`).
- **Erreurs métier** : les services lèvent `django.core.exceptions.ValidationError` avec un
  message en français, affichable tel quel dans l'admin.
- **Tests** dans `budget/tests/`, un fichier par axe de la spec section 6, données fictives
  créées dans le test (ou une petite fabrique locale), jamais chargées depuis un fichier réel.

## Commandes utiles

Une commande n'est notée ici qu'une fois vérifiée. Toutes se lancent depuis la racine.

- Installation des dépendances : `poetry install`.
- Vérification du projet : `poetry run python manage.py check`.
- Migrations : `poetry run python manage.py makemigrations <app>` puis `migrate` ; contrôle
  qu'aucune migration ne manque : `poetry run python manage.py makemigrations --check --dry-run`.
- Tests (base SQLite en mémoire) : `poetry run pytest` (ou `poetry run pytest <app>`) ; `poetry run python manage.py test` lance les mêmes.
- Statiques de production : `poetry run python manage.py collectstatic --noinput` (vers `staticfiles/`).
- Serveur de production en local (après `collectstatic`) : `DEBUG=False GUNICORN_BIND=127.0.0.1:8001 poetry run gunicorn` ; une variable d'environnement l'emporte sur `.env`.
- Image : `podman build -t folio:dev .` ; essai sans volume : `podman run -d --name folio-test -p 127.0.0.1:8002:8000 -e SECRET_KEY=test-only-key folio:dev`, puis `podman logs folio-test`, `curl -sI http://127.0.0.1:8002/admin/` (302), `podman stop folio-test` (moins d'une seconde) et `podman rm folio-test`.
- Compose (podman-compose derrière `podman compose`, forcé par `PODMAN_COMPOSE_PROVIDER=podman-compose` : voir « Pièges rencontrés ») : `FOLIO_PORT=8002 podman compose up -d --build --force-recreate` (variable à redonner à chaque `up`, sinon port 8000), `podman compose logs folio`, `podman compose exec folio python manage.py ...`, `podman compose down` (garde les volumes `folio_db` / `folio_media`) ; utilisateur fictif sans saisie : `podman compose exec -e DJANGO_SUPERUSER_PASSWORD=... folio python manage.py createsuperuser --noinput --username ... --email ...`.
- Sauvegarde (service `folio` démarré) : `sh scripts/backup_db.sh` ; affiche le dossier créé dans `backups/` (bannière de podman-compose sur stderr, sans effet).
- Restauration dans des volumes neufs, sans `up` préalable (il créerait une base vide) : `sh scripts/restore_backup.sh backups/<date>_<heure>` puis `podman compose up -d`. Essai sans toucher aux volumes `folio_*` : `COMPOSE="podman compose -p foliodst" sh scripts/restore_backup.sh ...` (projet jetable), puis `podman compose -p foliodst down -v`.
- Instance jetable sur base vierge (recette, essai manuel) : `FOLIO_PORT=8002 podman compose -p foliorecette up -d --no-build` (`--build` si l'image `localhost/folio:latest` est absente ou plus ancienne que le code ; vérifier par `podman images`), puis `podman compose -p foliorecette down -v` ; pour `DEBUG=False` malgré le `.env` local, ajouter avant `up` `-f docker-compose.yml -f <fichier>` dont le service `folio` porte `environment: {DEBUG: "False"}` (gardé hors du projet).
- Ticket autonome (un ticket de `tasks/queue/` committé sur `master`), lancé depuis la racine :
  ```
  systemd-run --user --unit=folio-queue --collect \
    -p WorkingDirectory="$PWD" \
    -E PATH="$PWD/.venv/bin:$HOME/.local/bin:/usr/local/bin:/usr/bin" \
    -E VIRTUAL_ENV="$PWD/.venv" -E PYTHONUNBUFFERED=1 \
    systemd-inhibit --what=sleep:idle --mode=block --who=folio-queue --why="Ticket NNN" \
    python3 scripts/run_queue.py --max-turns 100 --timeout 1800
  ```
  Service utilisateur transitoire : survit à la fermeture du terminal, `--collect` l'efface à la fin même en échec (le nom `folio-queue` redevient libre). Il reçoit l'environnement du gestionnaire `systemd --user` (`systemctl --user show-environment`), pas celui du shell, d'où `PATH` (`.venv/bin`, `claude` dans `~/.local/bin`) et `VIRTUAL_ENV` explicites ; une `ANTHROPIC_API_KEY` exportée dans le shell n'y passe pas (`run_queue.py` la refuse de toute façon). `PYTHONUNBUFFERED` : journal en direct. `systemd-inhibit` bloque la mise en veille pendant l'exécution. Suivi : `journalctl --user -u folio-queue -f` ; état : `systemctl --user status folio-queue` ; arrêt : `systemctl --user stop folio-queue`. Aucune espace après un `\` de fin de ligne, sinon la commande est coupée. Limites : tickets 002 à 006 entre 21 et 69 tours, moins de 5 minutes d'agent ; 100 tours laissent de la marge à un ticket de gabarits, 1800 s ne coupent qu'un agent bloqué.
- Revue d'une branche d'agent sans worktree ni changement dans le dépôt (vérifié le 2026-12-12) : exporter la branche par
  `git archive agent/<ticket> | tar -x -C <dossier temporaire>`, puis y lancer `manage.py check`,
  `makemigrations --check --dry-run` et `-m pytest -q` avec le Python de `.venv/` du dépôt
  (chemin absolu) et `SECRET_KEY=review-only` ; `manage.py sqlmigrate <app> <numéro>` montre le
  SQL d'une migration (contraintes `CHECK`, reconstruction de table sous SQLite). Refus de
  permission de l'agent : clé `permission_denials` de `tasks/logs/<ticket>_<date>_claude.json`.
- Lecture d'un `PRAGMA` sur la vraie base (pas de CLI `sqlite3`) :
  `poetry run python manage.py shell -c "from django.db import connection
  with connection.cursor() as c: c.execute('PRAGMA journal_mode'); print(c.fetchone())"`.

### Versions figées

- Machine de développement (constaté le 2026-12-08) : Python 3.15.2, Poetry 2.4.3,
  Podman 6.2.1 (pas de Docker), Git 2.56.1, **pas de CLI `sqlite3`**. Constaté le 2026-12-11 :
  Podman 5.8.9, podman-compose 1.5.0 et paquet `docker-compose-plugin` 5.7.0 installé.
- Installées le 2026-12-08 (`poetry.lock`) : Django 6.1.4 (prend officiellement en charge
  3.15), django-unfold 0.112.0 (borné `<0.113` : API encore instable en 0.x),
  django-environ 0.14.0, whitenoise 6.12.0, gunicorn 27.0.1 (ces trois derniers ne déclarent
  pas encore 3.15 ; Python pur, fonctionnent), asgiref 3.13.0, sqlparse 0.6.1.
- Installées le 2026-12-10 : Pillow 13.0.0 (requis par `ImageField`) ; groupe `dev`, absent de
  l'image : pytest 9.2.0, pytest-django 4.14.0.
- Installé le 2026-12-13 sur la machine de développement : `git-filter-repo` (paquet `dnf`),
  qui a servi à réécrire l'historique avant le passage en public. Depuis, tous les commits
  sont signés de l'adresse noreply GitHub de l'auteur, jamais de son adresse personnelle.
  Sur GitHub, « Block command line pushes that expose my email » refuse un push qui
  l'exposerait.

### Pièges rencontrés

- **`env.path()` de django-environ** renvoie un `environ.Path`, dont `__contains__` plante
  sur le test `"mode=memory" in NAME` de Django (`AttributeError: ... '__root__'`). Toujours
  écrire `Path(env("VAR", default=str(...)))` pour un chemin de réglage.
- **Mode WAL invérifiable en test** : la base de test SQLite est en mémoire
  (`journal_mode` = `memory`) ; le WAL se contrôle sur la vraie base (commande ci-dessus).
- **`IntegrityError` / `ProtectedError` attendue dans un `TestCase`** : l'entourer de
  `transaction.atomic()` (`with self.assertRaises(...), transaction.atomic():`), sinon la
  transaction du test est cassée et toute requête suivante lève `TransactionManagementError`.
- **Exception dans `bulk_update()` ou le manager M2M (`add`, `remove`, `set`, `clear`)** : ces
  méthodes ouvrent un `atomic(savepoint=False)` ; même une `ValidationError` levée dedans casse
  la transaction du `TestCase`. Entourer l'appel de `transaction.atomic()` dans le test.
- **Écrire les membres d'une transaction** : un seul `tx.members.set([...])` juste après sa
  création ; tout second ajout est refusé (`TransactionMember`). Un `ModelAdmin` ne peut pas
  lister `members` dans `fields` (`admin.E013`) : passer par un champ de formulaire.
- **`upload_to` d'un `FileField`** est référencé par les migrations par son chemin d'import
  (`documents.models.document_upload_path`) : ne jamais renommer ni déplacer la fonction.
- **Exception levée pendant un `save()`** (par exemple depuis `upload_to`) dans un `TestCase` :
  `save_base()` marque la transaction englobante à annuler (`mark_for_rollback_on_error`) ;
  entourer l'appel de `transaction.atomic()` dans le test.
- **Contrôle « déjà existant » d'un service** (solde initial, déjà annulée, double pointage) : le faire par une requête **dans** le `transaction.atomic()` (verrou `IMMEDIATE` pris à l'ouverture), jamais par `hasattr(tx, "reversal")`, dont le cache d'instance peut être périmé.
- **Somme de décimaux sous SQLite** : Django ne quantifie à `decimal_places` que les colonnes
  (`Col`) ; un `Sum`, un `Coalesce` ou une `Subquery` revient en `Decimal` à 15 chiffres
  significatifs (`Decimal("-0.300000000000000")`, `Decimal("0")`) : égal numériquement, mais
  mal affiché. `assertEqual` ne le voit pas : comparer aussi `str()` dans les tests. Remède :
  `output_field=_cents()` de `budget/services/balances.py` (`from_db_value` arrondit au centime).
- **Importer une classe de test d'un autre module** (`from budget.tests.test_balances import ...`) : le chargeur `unittest` exécute toutes les `TestCase` présentes dans le module, importées comprises. N'importer qu'une classe sans méthode `test_*` (`BalanceAssertions`), sinon ses tests tournent deux fois.
- **Tests qui déposent des fichiers** : hériter de `documents.tests.base.TemporaryMediaTestCase`,
  sinon les fichiers fictifs restent dans le vrai `media/` (le disque n'est pas annulé avec la
  base).
- **Champ de formulaire déclaré à la main dans un admin Unfold** (hors modèle) : Unfold ne stylise que les champs du modèle (`formfield_overrides`) ; donner le widget explicitement (`unfold.widgets.UnfoldAdminDecimalFieldWidget`, `UnfoldAdminSingleDateWidget`…), sinon il reste brut.
- **Remplacer un gabarit d'Unfold** (`admin/index.html`…) : `unfold` est en tête de `INSTALLED_APPS`, donc un gabarit du même nom dans `<app>/templates/` n'est jamais trouvé ; il va dans `templates/` à la racine (`TEMPLATES["DIRS"]`, lu avant les apps).
- **Classes CSS dans un gabarit Unfold** : le CSS Tailwind d'Unfold est précompilé ; une classe qu'Unfold n'utilise pas (`list-disc`, `items-end`) est ignorée sans erreur. Vérifier par `grep` dans `.venv/lib/python3.15/site-packages/unfold/static/unfold/css/styles.css`.
- **Filtre de gabarit `add` entre texte et nombre** : `"Total : "|add:montant` rend `""` sans erreur si `montant` est un `Decimal` ou un entier. Mettre d'abord le nombre en texte (`{% with t=montant|euros %}`, `|stringformat:"d"`), puis `add`.
- **Deux filtres de gabarit de même nom** (`euros` de `budget_format` et de `projects_format`) : dans un gabarit qui charge les deux bibliothèques, le dernier `{% load %}` l'emporte sans message. Ne jamais les charger ensemble.
- **Badge Unfold** (`@display(label={...})`) : renvoyer `(clé, texte)` ; renvoyer `""` pour un tiret, jamais `None` (affiché « None » dans un badge).
- **Montant affiché par `euros` (`budget/formatting.py`, filtre de gabarit `|euros`)** : l'espace avant `€` est insécable (U+00A0). Dans un `assertContains`, écrire `"457,50 €"` ; une espace ordinaire ne trouve rien.
- **Saisie hors modèle dans un `ModelForm` d'admin** : un champ déclaré qui porte le nom d'un champ du modèle est recopié sur l'instance (`construct_instance`) puis validé par `full_clean()` (contraintes `CHECK` comprises), et un M2M est réécrit par `save_m2m()`. Lui donner un autre nom (`entered_amount`, `concerned_members`) : Django l'ignore et exclut de la validation les contraintes sur le champ du modèle.
- **Action `delete_selected` et droits par objet** : elle n'appelle `has_delete_permission(request)` que **sans objet** (seule la permission Django compte), puis supprime tout le `QuerySet` coché ; un contrôle par objet (rôle de `projects`) doit être refait dans `delete_queryset` / `get_deleted_objects`, ou l'action retirée.
- **Filtre de liste sur une clé étrangère** (`list_filter = ["project"]`) : `RelatedFieldListFilter` liste **toutes** les lignes du modèle visé, même hors de `get_queryset` ; pour un modèle cloisonné (`projects`), écrire `("project", admin.RelatedOnlyFieldListFilter)`, qui ne liste que les valeurs présentes dans `get_queryset`.
- **Erreur d'un service appelé par `ModelAdmin.save_model`** : l'admin n'appelle `save_model` qu'une fois le formulaire valide et ne peut plus l'afficher (exception non gérée, 500). Soit le formulaire valide tout ce que le service refuserait (`TransactionCreationForm`), soit le service est appelé à la fin de la validation du formulaire (`_post_clean`, `SupplyItemCreationForm`), dans l'`atomic()` de la vue. Cette seconde voie écrit dès `is_valid()` : elle ne tient que si aucun inline n'accompagne le formulaire. Un inline invalide fait réafficher la page **sans exception**, l'`atomic()` ne s'annule pas et l'objet reste en base ; avant d'ajouter un inline à `SupplyItemAdmin`, déplacer l'appel du service.
- **`formset.save(commit=False)`** renvoie les lignes **modifiées et** nouvelles : pour écrire soi-même ligne par ligne (services), lire `formset.new_objects`, `changed_objects` et `deleted_objects`, jamais la valeur de retour (sinon les modifications partent par `save()` sans passer par le service).
- **`CaptureQueriesContext`** relit le journal des requêtes à chaque accès : lire `len(ctx)` juste après le bloc, avant toute autre requête du client de test (`request_started` vide le journal).
- **Aucune action autorisée dans une liste d'admin** : Django met `action_form` à `None` (pas de menu). Pour tester qu'une action est cachée, laisser à l'utilisateur une autre action (par exemple `delete_selected` avec la permission `delete`).
- **Menu latéral Unfold** : une liste `SIDEBAR["navigation"]` non vide remplace tout le menu automatique (toutes les pages à lister) ; `permission` doit être une fonction de `request` (un booléen est lu comme refus) ; une entrée est active dès que son URL est **contenue** dans l'URL courante : une page personnalisée sous `/admin/<app>/<modèle>/` allume aussi l'entrée du modèle, poser `active` soi-même (`config/navigation.py`).
- **Vérifier Gunicorn en local** : le `runserver` de l'auteur écoute souvent sur `127.0.0.1:8000` ; Gunicorn sur le même port ne démarre pas et les `curl` interrogent `runserver` (`DEBUG` actif, `max-age=0`). Lancer Gunicorn sur un autre port (`GUNICORN_BIND`), l'arrêter par son PID (`kill $!`), jamais par `pkill -f gunicorn`, qui tue aussi le shell dont la commande contient le mot.
- **Tests sans `collectstatic`** : WhiteNoise affiche `UserWarning: No directory at: …/staticfiles/` ; sans conséquence.
- **`.dockerignore`** : un motif ne vaut qu'à la racine du contexte, contrairement à `.gitignore` ; écrire `**/__pycache__/` pour toute profondeur.
- **Podman et noms d'image courts** (`python:3.15-slim`) : résolution interactive ou refus ; toujours écrire `docker.io/library/...`.
- **Gunicorn ≥ 25.1 ouvre un socket de contrôle** dans `$XDG_RUNTIME_DIR` ou `$HOME/.gunicorn/` : sans dossier personnel (utilisateur `folio` de l'image), `ERROR Control server error: Permission denied` à chaque démarrage ; désactivé par `control_socket_disable` dans `gunicorn.conf.py`.
- **`collectstatic` : « 3 skipped due to conflict »** est normal : trois JS de `admin/` fournis aussi par Unfold, dont la version gagne (en tête de `INSTALLED_APPS`).
- **Journaux du conteneur** : le processus principal de Gunicorn écrit en UTC, les workers (Django) en heure de Paris ; pas de `TZ` dans l'image pour l'instant.
- **Image sans `gzip`** (seul `tar` est présent dans `python:3.15-slim-trixie`) : `tar -czf` échoue dans le conteneur ; archiver sans compression ou compresser sur l'hôte.
- **Sortir un fichier binaire d'un conteneur** : `podman compose exec -T` (sans TTY, sinon les octets sont altérés) et redirection sur l'hôte ; ne jamais monter un dossier de l'hôte pour y faire écrire `folio` (UID 1000 du conteneur = UID 100999 de l'hôte sous Podman rootless, refusé).
- **`podman compose down -v`** supprime aussi les volumes `folio_db` et `folio_media`, donc la base et les fichiers : réservé aux essais locaux, jamais sur le serveur.
- **`down -v` ignore les volumes sans étiquette compose** (créés par un `podman run -v nom:...`), sans erreur : ne pas créer ainsi un volume du projet ; sinon `podman volume rm <nom>`, conteneurs arrêtés.
- **zsh ne découpe pas une variable en mots** : `$COMPOSE up` échoue en ligne de commande (« commande introuvable ») ; écrire les essais dans un script lancé par `sh`, et vérifier qu'un état comparé n'est pas vide.
- **`podman compose` choisit `docker-compose` s'il est installé** (paquet `docker-compose-plugin`, constaté le 2026-12-11) : il exige le socket `podman.socket`, inactif, et échoue (`failed to connect to the docker API at unix:///run/user/1000/podman/podman.sock`). Exporter `PODMAN_COMPOSE_PROVIDER=podman-compose` (ou le mettre devant chaque commande, `backup_db.sh` et `restore_backup.sh` compris), sans rien changer sur la machine. Le préfixe devient inutile si l'auteur désinstalle le plugin.
- **podman-compose ne recrée pas un conteneur existant après `up -d --build`** : l'image est reconstruite, mais `folio_folio_1` redémarre sur l'ancienne (302, ancien code ; constaté le 2026-12-11). Toujours ajouter `--force-recreate` après une modification du code (procédure : `docs/DEPLOIEMENT.md`).
- **`podman compose`** écrit sur stderr la bannière « Executing external compose provider » à chaque appel ; pour lire une sortie dans un script, rediriger `2>/dev/null`. Le conteneur s'appelle `folio_folio_1` (nommage de podman-compose ; Docker Compose dirait `folio-folio-1`) : toujours viser le service (`exec folio`), pas le nom du conteneur.
- **Page d'admin avec un inline, même en lecture seule** : un POST de test sur la page de modification doit contenir `<related_name>-TOTAL_FORMS` et `-INITIAL_FORMS`, sinon rien n'est enregistré.
- **Montant posté par un test** : l'écrire avec un point (`"1500.00"`) ; une virgule est refusée (« Saisissez un nombre. », `DecimalField` sans `localize`). Dans un navigateur, le champ `type="number"` envoie toujours un point.
- **Deux instances de Folio dans le même navigateur** (développement et essai) : les cookies ignorent le port, donc se connecter à `127.0.0.1:8002` déconnecte de `127.0.0.1:8000`. Ouvrir l'essai en fenêtre privée.
- **`pytest` ne collecte que les fichiers de `python_files`** (`pyproject.toml` : `test_*.py` et
  `tests.py`) : un test placé ailleurs est ignoré sans message.
- **`poetry` lancé dans une copie du projet** installe dans le `.venv` actif (`VIRTUAL_ENV`),
  donc dans le vrai : `unset VIRTUAL_ENV` avant un essai isolé.
- **Worktree Git sans `.env`** (ignoré, donc absent) : `manage.py` et les tests y échouent sur
  `ImproperlyConfigured: Set the SECRET_KEY` ; fournir `SECRET_KEY` par l'environnement. Un
  worktree ne contient aussi que ce qui est **committé** (`CLAUDE.md`, `docs/`, `tasks/`).
- **Dépôt dont l'historique a été réécrit** (`git filter-repo`, 2026-12-13) : `git pull` tente
  de fusionner deux historiques sans ancêtre commun. Remise à niveau : `git fetch origin`, puis
  vérifier que `git rev-parse HEAD^{tree} origin/master^{tree}` donne deux valeurs égales
  (sinon arrêt), puis `git reset --hard origin/master`, `git reflog expire --expire=now --all`
  et `git gc --prune=now`. Les fichiers ignorés (`.env`, base, `media/`, `backups/`) ne sont
  pas touchés ; avec des arbres égaux, inutile de reconstruire l'image. Le `fetch` d'un dépôt
  privé demande les identifiants GitHub, que le shell de Claude n'a pas : l'auteur le lance
  dans son terminal, depuis la racine du dépôt.
- **Fusion d'un ticket autonome** : `git merge --ff-only agent/<ticket>` **avant** de committer
  l'archivage du ticket (`tasks/queue/` → `tasks/done/`) ; dans l'ordre inverse, `master` et la
  branche divergent et l'avance rapide est refusée (« Pas possible d'avancer rapidement ») ;
  remède : `git rebase master agent/<ticket>`, `git checkout master`, puis la fusion.
- **`migrate` est bloqué par le filtre de permissions** de Claude Code : l'auteur le tape avec
  `! poetry run python manage.py migrate`.
- **`createsuperuser` est interactif** : Claude ne peut pas le lancer ; l'auteur le tape
  avec `! poetry run python manage.py createsuperuser`.

## Fin de tâche et réinitialisation du contexte

(Mode interactif ; en autonome, voir « Workflow hybride ».) Une session = une tâche. Une tâche est terminée quand toutes les modifications proposées
ont été validées par moi, écrites par toi ET vérifiées (relecture du fichier, `git diff`, tests verts ou
essai dans le navigateur).

À ce moment-là, et seulement à ce moment-là :

1. Mets à jour les fichiers `CLAUDE.md` concernés : décisions prises pendant la session dans
   le fichier de leur thème, carte du code, commandes vérifiées, pièges rencontrés. Après le
   `/clear`, tout ce qui n'est pas écrit dans un `CLAUDE.md` ou dans `docs/` sera perdu.
2. Propose un **message de commit** décrivant le travail de la session, dans un bloc de code
   prêt à copier : en anglais, au format Conventional Commits (`feat(budget): ...`,
   `fix(admin): ...`, `chore(docker): ...`), une ligne de résumé de 72 caractères maximum,
   puis un corps qui explique le *pourquoi* et liste les changements. Liste aussi les
   fichiers à indexer (`git add ...`), car l'arbre de travail peut contenir des modifications
   d'autres tâches. N'inclus jamais de ligne `Co-Authored-By` dans le message de commit.
3. Termine ta réponse par ce bloc :

---
✅ **Tâche terminée** : <résumé en une phrase>
📝 **CLAUDE.md** : <fichiers `CLAUDE.md` mis à jour et ce qui a changé, ou « rien à mettre à jour »>
🗺️ **docs/ROADMAP.md** : <points cochés/modifiés pendant la session, ou « rien à modifier »>
📚 **Documentation** : <modifications de `docs/SPEC.md` (le détail est plus haut dans la réponse), extraits de `README.md` à modifier, ou « rien à modifier »>
💾 **Commit** : <fichiers à indexer ; le message est dans le bloc de code juste au-dessus>
➡️ **Tâche suivante suggérée** : <le prochain ticket de `docs/ROADMAP.md`, le brouillon déposé dans `tasks/drafts/`, et le mode conseillé (autonome ou interactif)>
🔄 **Quitte (`/exit`) et relance `claude`** pour repartir d'un contexte propre avec ce
fichier rechargé (un simple `/clear` ne relit pas forcément CLAUDE.md), puis envoie :
> <prompt prêt à copier pour démarrer la tâche suivante, qui nomme les sections de
> `docs/SPEC.md` et les `CLAUDE.md` de sous-dossiers à lire>
---

Règles :
- Tu ne peux pas exécuter `/exit` toi-même : tu me le demandes explicitement.
- Ne propose jamais de `/clear` tant que des modifications validées ne sont pas écrites.
- Si la session devient lourde avant la fin de la tâche (nombreux fichiers lus, plusieurs
  pistes abandonnées), signale-le et propose `/compact <ce qu'il faut garder>`.
- Après toute modification d'un `CLAUDE.md` en cours de session, rappelle-moi qu'elle ne sera
  prise en compte qu'au prochain `/compact`, à l'ouverture de `/memory`, ou après un redémarrage.
