# Spécification maître & architecture en monolithe modulaire — projet `folio`

> Document maître de la suite `folio` (importé le 2026-12-08). Il fixe le découpage en
> applications, leurs dépendances et les spécifications de `documents`, `inventory` et
> `projects`. **La spécification détaillée de `budget` reste `docs/SPEC.md`** (avec ses
> décisions déjà prises) : la section 6 ci-dessous n'en recopie rien et ne liste que ce qui
> change pour `budget`. Les écarts avec le texte importé sont tracés dans le journal
> (section 11).

## 1. Vision globale & feuille de route

**`folio`** est une suite web **auto-hébergée** (serveur Linux / Docker derrière Tailscale)
regroupant les outils personnels et domestiques du foyer dans un **monolithe modulaire
Django**, une seule base **SQLite WAL**, un seul stockage `media/` et une interface unique
**Django Unfold**.

### Ordre d'implémentation
1. **Socle V1 (en cours — mode interactif avec revue de diffs)** :
   * `accounts` : modèle utilisateur unique `User(AbstractUser)` (déjà initialisé).
   * `documents` : coffre documentaire **100 % agnostique** partagé entre toutes les apps
     (**prochaine étape immédiate**).
   * `budget` : grand livre immuable, comptes bancaires, virements internes, charges fixes,
     prorata foyer et alertes d'approvisionnement (modèles de référence et grand livre déjà
     en place ; suite dans `ROADMAP.md`).
2. **Extensions planifiées (après validation de Folio V1 — pipeline autonome `git worktree`
   via `tasks/queue/`)** :
   * `inventory` : gestion multi-inventaires par espace (`Atelier`, `Cave`, `Bureau`,
     `Grenier`), codes de bac manuels (`A-4-2`) et mouvements de stock atomiques.
   * `projects` : suivi de projets collaboratif multi-domaines (`Dev`, `Travaux`,
     `Bricolage`, `Électronique`, `Homelab`), connecté nativement à `documents` et
     `inventory`.

---

## 2. Stack technique, conventions & exploitation

* **Python 3.15** et **Django 6.x** : décision du 2026-12-08, voir `docs/SPEC.md` section 2 et
  son journal (le texte importé indiquait Python 3.12+ / Django 5.x, voir section 11).
  Gestion des dépendances via **Poetry** (`virtualenvs.in-project = true`).
* **Django Unfold** : interface unique desktop et tablette/mobile ; aucun frontend custom en
  V1.
* **Base de données** : **SQLite** en mode **WAL** (`PRAGMA journal_mode=WAL;
  PRAGMA foreign_keys=ON;`).
* **Déploiement** : `Dockerfile` + `docker-compose.yml` (Gunicorn + WhiteNoise, volumes
  persistants pour SQLite et `media/`), avec un script `scripts/backup_db.sh` de sauvegarde à
  chaud de la base couplée à l'archivage de `media/` (méthode : `docs/SPEC.md` section 2 et
  journal du 2026-12-09, point ouvert n° 7 tranché). Les fichiers de `media/` (toutes les apps)
  sont privés : servis par Django (`config/views.py`, route `MEDIA_URL` de `config/urls.py`)
  aux seuls utilisateurs de l'admin (actifs et `is_staff`, par `admin.site.admin_view`),
  jamais par WhiteNoise ni par `static()`.
* **Conventions de langue** :
  * **Code, noms de modèles/champs, services, docstrings, commentaires et tests strictement
    en anglais.**
  * **Interface utilisateur (`verbose_name`, libellés, menus, messages) en français.**
* **Précision numérique obligatoire** : `DecimalField(max_digits=10, decimal_places=2)` et
  `decimal.Decimal` (`ROUND_HALF_UP`) pour tout montant monétaire et toute quantité de stock.
  **Aucun `FloatField` ni `float`.**
* **Séparation métier** : toute logique de création, validation complexe, calcul, permission
  ou export vit dans `<app>/services/`.
* **Aucune donnée personnelle en seed** : toutes les vraies données sont saisies
  manuellement après déploiement ; des données fictives servent uniquement dans
  `<app>/tests/`.

---

## 3. Graphe de dépendances & règles d'isolation inter-apps

Pour éviter tout couplage caché et permettre à des agents isolés de travailler sur une app
sans impacter les autres :

### 3.1 Hiérarchie stricte (graphe acyclique dirigé — zéro cycle autorisé)
* **Niveau 0 — `accounts`** : ne dépend d'aucune app métier.
* **Niveau 1 — `documents`** : dépend uniquement de `accounts`
  (`settings.AUTH_USER_MODEL`). Ne connaît ni `budget`, ni `inventory`, ni `projects`.
* **Niveau 2 — `budget` & `inventory`** :
  * `budget` dépend uniquement de `accounts` et `documents`.
  * `inventory` dépend uniquement de `accounts` (et optionnellement `documents` si besoin de
    notices).
  * `budget` et `inventory` ne s'importent jamais mutuellement.
* **Niveau 3 — `projects`** : dépend de `accounts`, `documents` et `inventory` (pour
  consulter et prélever du stock depuis `SupplyItem`).

### 3.2 Contrats inter-applications
1. **Interdiction d'écriture directe sur les modèles d'une autre app** : interdit d'appeler
   `.save()`, `.update()` ou `.delete()` sur un modèle appartenant à une autre app.
2. **Services publics obligatoires** : toute action inter-apps passe par une fonction
   publique dans `<app>/services/` exécutée dans `transaction.atomic()` (ex. `projects`
   appelle `inventory.services.stock.adjust_stock(...)`).
3. **Liaison documentaire portée par les consommateurs** : pas de `GenericForeignKey`
   (`ContentType`) ni de clés étrangères vers les apps métier dans `documents`. Chaque modèle
   consommateur déclare un `ManyToManyField("documents.Document", blank=True, ...)`.
4. **Cloisonnement de `MEDIA_ROOT`** : chaque app stocke ses fichiers dans son sous-dossier
   dédié (`media/documents/...`, `media/inventory/...`).

---

## 4. App `accounts` (socle utilisateur)

* Modèle `accounts.User` héritant de `django.contrib.auth.models.AbstractUser`
  (`AUTH_USER_MODEL = "accounts.User"`).
* `__str__()` : retourne `self.first_name or self.username`.
* Partagé nativement par `documents`, `budget`, `inventory` et `projects`.

---

## 5. App `documents` — coffre documentaire 100 % agnostique *(prochaine étape immédiate)*

L'application `documents` stocke et exporte tout fichier du foyer (quittances, factures,
tickets, fiches de paie, avis d'imposition, relevés, baux, plans FreeCAD, schémas
électroniques, photos, notices) **sans aucun type de document codé en dur ni champ
spécifique à un métier**.

### 5.1 Modèles (2 tables)

#### `DocumentTag`
Étiquettes libres et configurables permettant de classer et filtrer des lots de fichiers
(ex. *Dossier banque*, *Quittance*, *Facture*, *Plan*, *Datasheet*) sans coupler
`documents` à un domaine métier.
* `name` (`CharField(max_length=80)`, unique)
* `slug` (`SlugField(max_length=90)`, unique)
* `__str__()` : retourne `self.name`.

#### `Document`
* `title` (`CharField(max_length=200)` — ex. *« Quittance loyer décembre 2026 »*, *« Plan
  établi cave »*)
* `file` (`FileField(upload_to=document_upload_path)`, validé via
  `FileExtensionValidator(allowed_extensions=["pdf", "jpg", "jpeg", "png", "webp", "dxf",
  "stl", "md", "txt"])` — sans `svg`, voir le journal)
* `period` (`CharField(max_length=7)`, blank=`True`, db_index=`True` — format `YYYY-MM`
  optionnel ; validé s'il est renseigné par `validate_period` de `common/validators.py`,
  partagé avec `budget`)
* `tags` (`ManyToManyField(DocumentTag)`, blank=`True`, related_name=`"documents"`)
* `notes` (`TextField`, blank=`True`)
* `uploaded_by` (`ForeignKey(settings.AUTH_USER_MODEL)`, on_delete=`PROTECT`,
  related_name=`"uploaded_documents"`)
* `uploaded_at` (`DateTimeField`, auto_now_add=`True`)
* `class Meta`: `ordering = ["-uploaded_at"]`.
* **Stockage (`document_upload_path`)** :
  * Si `period` est renseigné : `documents/<YYYY>/<MM>/<uuid8><ext>`.
  * Si `period` est vide (document intemporel comme un bail, un contrat ou un plan) :
    `documents/general/<uuid8><ext>`.
  * Le chemin est fixé au dépôt : modifier `period` ensuite ne déplace pas le fichier.
  * Le nom d'origine du fichier est abandonné (il peut contenir des données personnelles ou
    des caractères gênants ; `title` décrit le fichier) et l'extension est mise en minuscules.
  * `document_upload_path` revalide elle-même `period` (`validate_period`) avant d'en faire
    un nom de dossier : `objects.create()` ne lance pas les validateurs de champ.
* **Fichiers orphelins acceptés en V1** : supprimer un `Document`, ou remplacer son fichier,
  laisse l'ancien fichier sur le disque (Django ne supprime jamais un fichier de lui-même).
  Aucun nettoyage automatique.

### 5.2 Services (`documents/services/`)
* **`documents.py`** : `create_document(*, title, file, uploaded_by, period="", notes="",
  tags=()) -> Document`, seul chemin de création d'un document pour les autres apps (section
  3.2, ex. le justificatif déposé depuis `TransactionAdmin`). `full_clean()` avant toute
  écriture (aucun fichier refusé n'atteint le disque), puis enregistrement et étiquettes dans
  un même `transaction.atomic()` ; lève `ValidationError` avec des messages en français.
* **`exports.py`** : `build_documents_zip(documents_queryset) -> BytesIO` génère une archive
  `.zip` en mémoire classant les fichiers par `<period_ou_general>/<nom_nettoye><ext>`, avec
  gestion automatique des collisions de noms (suffixe `_2`, `_3`, etc.). Précisions :
  * nom nettoyé = `slugify(title)` (ASCII, ni `/` ni `..` : aucune entrée ne sort de son
    dossier à l'extraction), `document` si le titre ne donne rien ;
  * documents pris du plus ancien au plus récent (`uploaded_at`, puis `pk`) : le plus ancien
    garde le nom sans suffixe, un même export donne toujours les mêmes noms ;
  * en cas de collision, premier suffixe libre (`_2`, `_3`, ...), un titre pouvant lui-même
    finir par `_2` ;
  * `period` revalidée (`validate_period`) avant de devenir un nom de dossier ;
  * fichier absent du disque : `ValidationError` en français, jamais d'archive incomplète
    silencieuse ;
  * chaque entrée porte la date de dépôt du document (heure locale).

### 5.3 Interface Unfold (`documents/admin.py`)
* **`DocumentAdmin`** :
  * CRUD complet (permet d'uploader des documents libres comme des documents rattachés
    ensuite à d'autres apps).
  * Recherche : `title`, `notes`, `tags__name`.
  * Filtres : `tags`, `period`, `uploaded_by`.
  * Renseigne automatiquement `uploaded_by = request.user` à la création seulement
    (`save_model`) ; `uploaded_by` et `uploaded_at` en lecture seule : modifier le document
    d'un autre membre ne change pas son déposant.
  * Étiquettes en `autocomplete_fields` (d'où `search_fields = ["name"]` sur
    `DocumentTagAdmin`).
  * Action en masse : **« Télécharger l'archive ZIP »** (appelle `build_documents_zip()`),
    soumise à la seule permission « voir » ; fichier `documents-AAAA-MM-JJ.zip` ; une
    `ValidationError` du service (fichier manquant) s'affiche en message d'erreur.
  * N'appelle pas `create_document` : le `ModelForm` de l'admin lance déjà `full_clean()` et
    Django enregistre la ligne puis les étiquettes dans sa propre transaction ; le service
    sert aux autres apps.
* **`DocumentTagAdmin`** : CRUD simple avec `prepopulated_fields = {"slug": ("name",)}`.

### 5.4 Tests automatisés (`documents/tests/`)
* Création d'un `Document` avec et sans `period`, vérification du chemin
  `document_upload_path`.
* Validation des extensions autorisées (rejet de `.exe`, `.sh`, etc.) et du format `period`.
* Association de `DocumentTag` et filtrage.
* Génération valide d'une archive `.zip` via `build_documents_zip()`, incluant la gestion
  des collisions de titres identiques.

---

## 6. App `budget` — Folio V1 (grand livre & budget foyer)

**Spécification de référence : `docs/SPEC.md`** (modèles, règles métier des services,
interface, tests, hors-périmètre, décisions). Le texte importé recopiait cette spécification
dans une version antérieure à plusieurs décisions (voir section 11) ; il n'est pas repris
ici pour éviter deux sources contradictoires.

Changements apportés à `budget` par l'architecture modulaire (reportés dans `docs/SPEC.md`) :
* Le modèle `Document` sort de `budget` pour devenir l'app `documents` (section 5) : plus de
  `document_type`, `is_bank_dossier`, ni de clés `transaction` / `account` / `member` ;
  `budget` passe de 8 à 7 tables propres.
* Les liens se font par des `ManyToManyField("documents.Document", blank=True)` déclarés dans
  `budget` : `HouseholdMember.documents` (`related_name="household_members"`),
  `BankAccount.documents` (`related_name="bank_accounts"`) et `Transaction.documents`
  (`related_name="transactions"`, table de liaison explicite `TransactionDocument` : liens
  jamais retirés, document rattaché non supprimable), sans jamais appeler
  `Transaction.save()`.
* L'export ZIP passe dans `documents/services/exports.py` ; `DocumentAdmin` passe dans
  `documents/admin.py`.
* `TransactionAdmin` : colonne **Justificatifs** et action **« + Joindre un justificatif »**
  (dépôt d'un document pré-rempli avec `period = tx.period` puis rattachement, sans modifier
  la transaction). `BankAccountAdmin` et `HouseholdMemberAdmin` :
  `autocomplete_fields = ["documents"]`.

---

## 7. App `inventory` — gestion multi-inventaires & stock *(extension 1 — pipeline autonome)*

Cataloguer le matériel, l'outillage, la quincaillerie et les composants électroniques (neufs
ou récupérés) répartis dans plusieurs pièces/espaces, avec recherche globale ou ciblée et
code de bac manuel.

### 7.1 Modèles (4 tables)

* **`Inventory`** : `name` (`CharField(max_length=100)`, unique), `slug`
  (`SlugField(max_length=110)`, unique), `description` (`TextField`, blank=`True`),
  `is_active` (`BooleanField`, default=`True`), `created_at`.
* **`ItemCategory`** : `name` (`CharField(max_length=80)`, unique), `slug`
  (`SlugField(max_length=90)`, unique), `is_active` (`BooleanField`, default=`True`).
* **`InventoryItem`** :
  * `inventory` (`ForeignKey(Inventory)`, on_delete=`PROTECT`, related_name=`"items"`)
  * `name` (`CharField(max_length=200)`), `reference` (`CharField(max_length=120)`,
    blank=`True`, db_index=`True`)
  * `category` (`ForeignKey(ItemCategory)`, on_delete=`PROTECT`, related_name=`"items"`)
  * `bin_code` (`CharField(max_length=30)`, db_index=`True` — ex. `"A-4-2"`, normalisé en
    majuscules sans espaces)
  * `quantity` (`DecimalField(max_digits=10, decimal_places=2)`, default=`Decimal("0.00")`)
  * `unit` (`CharField(max_length=30)`, default=`"pièce"`)
  * `min_stock_alert` (`DecimalField(max_digits=10, decimal_places=2)`,
    default=`Decimal("0.00")`)
  * `condition` (`CharField(max_length=15)`, choices : `NEW` *Neuf*, `SALVAGED`
    *Récupération*, `USED` *Occasion*, `TO_TEST` *À tester*, default=`NEW`)
  * `specs` (`TextField`, blank=`True`), `datasheet_url` (`URLField(max_length=500)`,
    blank=`True`)
  * `photo` (`ImageField(upload_to=item_photo_path)`, null=`True`, blank=`True`, extensions
    `["jpg", "jpeg", "png", "webp"]` -> `inventory/<inventory_slug>/<uuid8><ext>`)
  * `documents` (`ManyToManyField("documents.Document")`, blank=`True`,
    related_name=`"inventory_items"` — notices, datasheets locales)
  * `is_active` (`BooleanField`, default=`True` — masque un article qu'on ne peut plus
    supprimer)
  * `created_at`, `updated_at`
  * Propriétés : `is_low_stock` (`min_stock_alert > 0 and quantity <= min_stock_alert`),
    `full_location` (`f"{self.inventory.name} / {self.bin_code}"`), `cabinet_code` (premier
    segment avant `-`).
* **`StockMovement`** :
  * `item` (`ForeignKey(InventoryItem)`, on_delete=`PROTECT`, related_name=`"movements"`)
  * `delta` (`DecimalField(max_digits=10, decimal_places=2)` — positif = entrée, négatif =
    sortie, `!= 0`)
  * `quantity_after` (`DecimalField(max_digits=10, decimal_places=2)`)
  * `reason` (`CharField(max_length=20)`, choices : `INITIAL`, `RESTOCK`, `CONSUMED`,
    `PROJECT_USE`, `ADJUSTMENT`)
  * `performed_by` (`ForeignKey(settings.AUTH_USER_MODEL)`, null=`True`, blank=`True`,
    on_delete=`SET_NULL`)
  * `reference_note` (`CharField(max_length=255)`, blank=`True`)
  * `created_at` (`DateTimeField`, auto_now_add=`True`)

### 7.2 Services (`inventory/services/`)
* **`locations.py`** : `normalize_bin_code(raw_code: str) -> str` (strip, upper, validation
  regex `^[A-Z0-9]+(-[A-Z0-9]+){1,3}$` — accepte `A-4-2`, `B-12`, `MUR1-E2-B4`), appelé dans
  `InventoryItem.clean()` et `save()`.
* **`stock.py`** :
  * Exception `InsufficientStockError(ValidationError)`, message en français.
  * `adjust_stock(item_id, delta, reason, performed_by=None, reference_note="") ->
    StockMovement` : `transaction.atomic()` + `select_for_update()` ; refuse `delta == 0` ;
    refuse `quantity + delta < 0.00` ; met à jour `item.quantity` et enregistre le
    `StockMovement`.
  * `set_stock(item_id, quantity, performed_by=None, reference_note="") -> StockMovement` :
    après un comptage, amène le stock à la quantité réelle (écart calculé en base, motif
    `ADJUSTMENT`).
  * Création automatique d'un `StockMovement(reason=INITIAL)` lors de l'ajout d'un
    `InventoryItem` avec `quantity > 0`.
* **`queries.py`** : `search_inventory(query="", inventory_slug="", category_slug="",
  bin_prefix="", condition="", in_stock_only=False, low_stock_only=False)` — cherche dans
  tous les inventaires actifs si `inventory_slug` est vide, sinon dans l'inventaire ciblé
  (`icontains` sur `name`, `reference`, `bin_code`, `specs`). `bin_prefix` filtre par
  segments entiers, sans tenir compte de la casse : code égal au préfixe ou commençant par
  `<préfixe>-` (`A-4` trouve `A-4-2`, pas `A-40-1`).
* **`dashboard.py`** : `get_inventory_dashboard_context(request)` (filtrable via
  `?inventory=all|<slug>`).

### 7.3 Interface Unfold (`inventory/admin.py`)
* **`InventoryItemAdmin`** : colonnes `inventory`, `bin_code` (badge), `name`, `reference`,
  `category`, `quantity` + `unit`, `condition`, statut stock bas ; recherche globale (`name`,
  `reference`, `bin_code`, `specs`, `inventory__name`) ; filtres (`inventory`, `category`,
  `condition`, stock bas) ; actions en masse **« Retirer 1 unité (Consommé) »** et
  **« Ajouter 1 unité (Réappro) »** ; page **« Ajuster le stock »** par article (entrée, sortie
  ou comptage d'une quantité libre, avec note) ; `StockMovementInline` lecture seule ;
  `autocomplete_fields = ["documents"]`.
* **`StockMovementAdmin`** (lecture seule : `has_add_permission`, `has_change_permission`,
  `has_delete_permission` = `False`), **`InventoryAdmin`**, **`ItemCategoryAdmin`**.
* **Section Dashboard Inventaire** : sélecteur `?inventory=all|<slug>`, cartes KPI
  (Références en stock, Alertes stock bas, Articles de récupération, Mouvements 7 derniers
  jours), tableau répartition par inventaire, tableau alertes stock bas, tableau 15 derniers
  mouvements. Liens vers la liste filtrée « Stock bas » seulement là où la liste montre exactement les
  articles comptés : nombre de chaque ligne de la répartition, carte d'un inventaire choisi ;
  aucun lien sur la carte avec « Tous » (décidé le 2026-12-11), ni sur un nombre nul. En place
  depuis le 2026-12-11 (`inventory/templates/inventory/dashboard.html`, onglet Inventaire).

### 7.4 Hors-périmètre V1 (`inventory`) & file `tasks/queue/`
* **Hors-périmètre** : étiquettes QR/codes-barres PDF, transfert inter-inventaires dédié,
  plan 2D, import BOM KiCad/CSV, API REST externe.
* **Tickets** : `docs/ROADMAP.md`, tickets 001 à 008.

---

## 8. App `projects` — suivi de projets collaboratif multi-domaines *(extension 2 — pipeline autonome)*

Piloter et partager des projets personnels de toute nature (dev, homelab, travaux,
bricolage, aménagement, électronique) avec reprise à froid sans friction, fournitures liées
au stock `inventory` et ressources documentaires via `documents`.

### 8.1 Modèles (8 tables + liaisons M2M `documents.Document`)

* **`ProjectCategory`** : `name` (`CharField(max_length=80)`, unique), `is_active`
  (`BooleanField`, default=`True`).
* **`Project`** : `name` (`CharField(max_length=150)`), `slug` (`SlugField(max_length=160)`,
  unique), `category` (`ForeignKey(ProjectCategory)`, on_delete=`PROTECT`), `status`
  (`IDEA`, `ACTIVE`, `PAUSED`, `DONE`, `ARCHIVED`, default=`ACTIVE`), `description`,
  `next_action` (`CharField(max_length=255)`, blank=`True`), `budget_limit`
  (`DecimalField(10, 2)`, null=`True`, blank=`True`, `>= 0` par `MinValueValidator(0)` et
  contrainte `CHECK`, `0` accepté), `target_date` (`DateField`,
  null=`True`, blank=`True`), `documents` (`ManyToManyField("documents.Document")`,
  blank=`True`, related_name=`"projects"`), `created_at`, `updated_at`.
* **`ProjectMembership`** : `project` (`ForeignKey(Project)`, CASCADE,
  related_name=`"memberships"`), `user` (`ForeignKey(settings.AUTH_USER_MODEL)`, PROTECT,
  related_name=`"project_memberships"`), `role` (`OWNER`, `EDITOR`, `VIEWER`,
  default=`EDITOR`), `joined_at`. Contrainte `UniqueConstraint(fields=["project", "user"])`.
  Création d'un `Project` -> créateur ajouté automatiquement en `OWNER`. Interdiction de
  supprimer ou rétrograder le dernier `OWNER`. Le retrait d'un membre (`remove_member`) vide
  `assignee` des tâches du projet qui lui sont confiées, dans le même `atomic()` (décidé le
  2026-12-12, ancien point ouvert n° 3) ; ses tâches dans d'autres projets ne changent pas.
* **`Task`** : `project` (`ForeignKey(Project)`, CASCADE, related_name=`"tasks"`), `title`
  (`CharField(max_length=200)`), `description`, `status` (`TODO`, `IN_PROGRESS`, `WAITING`,
  `DONE`, default=`TODO`), `priority` (`LOW`, `MEDIUM`, `HIGH`, default=`MEDIUM`),
  `duration_bucket` (valeurs `15M`, `30M`, `1H`, `2H_PLUS`, default=`30M` ; noms de membres
  `MIN_15`, `MIN_30`, `HOUR_1`, `HOURS_2_PLUS`, une valeur commençant par un chiffre n'étant
  pas un identifiant Python), `energy_level` (`LOW`, `MEDIUM`, `HIGH`, default=`MEDIUM` ;
  classe de choix distincte de celle de `priority`), `assignee` (`ForeignKey(User)`, null=`True`,
  blank=`True`, SET_NULL, related_name=`"assigned_tasks"`), `waiting_reason`
  (`CharField(max_length=255)`, blank=`True`), `due_date` (`DateField`, null=`True`,
  blank=`True`), `completed_at` (`DateTimeField`, null=`True`, blank=`True` — renseigné
  automatiquement à `DONE`, remis à `None` si réouverte), `documents`
  (`ManyToManyField("documents.Document")`, blank=`True`, related_name=`"tasks"`),
  `created_at`, `updated_at`. Tri par défaut `["pk"]` (les vues trient elles-mêmes).
  `completed_at` est géré dans `save()` : un `QuerySet.update(status=...)` le contourne, les
  changements de statut passent donc par `save()`. **Validation `clean()`** : si `assignee`
  est renseigné, il doit être membre du `project`.
* **`SessionLog`** : `project` (`ForeignKey(Project)`, CASCADE,
  related_name=`"session_logs"`), `author` (`ForeignKey(User)`, PROTECT), `date`
  (`DateField`, default=`timezone.localdate`), `duration_minutes`
  (`PositiveSmallIntegerField`, null=`True`, blank=`True`, `>= 1` par `MinValueValidator(1)`
  et contrainte `CHECK` ; vide = durée non notée, `0` refusé), `summary` (`TextField`),
  `next_step` (`CharField(max_length=255)`, blank=`True` — met à jour `project.next_action`
  à la création s'il est renseigné), `created_at`. Tri par défaut `["-date", "-pk"]` (du plus
  récent au plus ancien).
* **`ProjectDecision`** : `project` (`ForeignKey(Project)`, CASCADE,
  related_name=`"decisions"`), `author` (`ForeignKey(User)`, PROTECT), `title`
  (`CharField(max_length=200)`), `status` (`PROPOSED`, `ACCEPTED`, `SUPERSEDED`,
  default=`ACCEPTED`), `context` (`TextField`, blank=`True`), `decision` (`TextField`),
  `created_at`, `updated_at`. Tri par défaut `["pk"]`.
* **`SupplyItem`** : `project` (`ForeignKey(Project)`, CASCADE, related_name=`"supplies"`),
  `task` (`ForeignKey(Task)`, null=`True`, blank=`True`, SET_NULL,
  related_name=`"supplies"`), `inventory_item` (`ForeignKey("inventory.InventoryItem")`,
  null=`True`, blank=`True`, SET_NULL, related_name=`"project_supplies"`), `name`
  (`CharField(max_length=200)` — recopié de `inventory_item.name` par `create_supply()` s'il est omis),
  `quantity` (`DecimalField(10, 2)`, default=`Decimal("1.00")`), `unit`
  (`CharField(max_length=30)`, blank=`True`), `estimated_unit_price` (`DecimalField(10, 2)`,
  null=`True`, blank=`True`), `actual_unit_price` (`DecimalField(10, 2)`, null=`True`,
  blank=`True`), `status` (`TO_BUY`, `ORDERED`, `RECEIVED`, `TAKEN_FROM_STOCK`,
  default=`TO_BUY`), `supplier_name` (`CharField(max_length=120)`, blank=`True`),
  `supplier_url` (`URLField(max_length=500)`, blank=`True`), `notes`, `created_at`,
  `updated_at`. Tri par défaut `["pk"]`. **Validation** : `quantity > 0`
  (`MinValueValidator(Decimal("0.01"))` et contrainte `CHECK`
  `supplyitem_quantity_positive`, `QUANTITY_NOT_POSITIVE_MESSAGE`) ; prix unitaires `NULL`
  ou `>= 0` (`MinValueValidator(Decimal("0.00"))` et contraintes `CHECK`
  `supplyitem_estimated_unit_price_not_negative` / `supplyitem_actual_unit_price_not_negative`,
  un seul `UNIT_PRICE_NEGATIVE_MESSAGE`), sur le modèle de `Project.budget_limit` ;
  `clean()` : si `task_id` et `project_id` sont renseignés, la tâche doit appartenir au
  projet (`TASK_OTHER_PROJECT_MESSAGE`, sous `task`). Le modèle ne remplit rien lui-même :
  `project` (depuis `task`) et `name` (depuis `inventory_item.name`) sont complétés par
  `create_supply()` (section 8.2).
* **`LinkType`** : `name` (`CharField(max_length=80)`, unique), `is_active`
  (`BooleanField`, default=`True`). Tri par défaut `["name"]`. Référentiel modifiable
  depuis l'admin, sans valeur pré-remplie ; un type utilisé ne se supprime pas, il se
  désactive.
* **`ExternalLink`** : `project` (`ForeignKey(Project)`, CASCADE,
  related_name=`"external_links"`), `task` (`ForeignKey(Task)`, null=`True`, blank=`True`,
  SET_NULL, related_name=`"external_links"`), `title` (`CharField(max_length=200)`), `url`
  (`URLField(max_length=500)`), `link_type` (`ForeignKey(LinkType)`, PROTECT, null=`True`,
  blank=`True`, related_name=`"external_links"` ; vide = non classé), `notes`, `created_by` (`ForeignKey(User)`,
  PROTECT), `created_at`. Tri par défaut `["pk"]`. **Validation `clean()`** : si `task` est
  renseignée, `task.project == project`.

*(`ForeignKey(User)` désigne partout `settings.AUTH_USER_MODEL`, voir `CLAUDE.md`.)*

### 8.2 Permissions & services (`projects/services/`)

* **Matrice des permissions (`permissions.py`)** (superusers : accès complet ; autres
  `is_staff=True`) :
  * `OWNER` : lecture, écriture tous objets du projet, gestion `ProjectMembership` et
    suppression du projet.
  * `EDITOR` : lecture et écriture (`Project` infos générales, `Task`, `SessionLog`,
    `ProjectDecision`, `SupplyItem`, `ExternalLink`, liens `documents`), mais interdit de
    gérer `ProjectMembership` ou supprimer le `Project`.
  * `VIEWER` : lecture seule sur le projet et tous ses objets rattachés.
  * Non-membre : aucun accès (ni lecture, ni écriture, ni visibilité dans les listes
    déroulantes).
  * Fonctions centrales : `get_role(user, project)`, `get_accessible_projects(user)`,
    `get_editable_projects(user)`, `can_view_project(user, project)`,
    `can_edit_project(user, project)`, `can_manage_members(user, project)`,
    `can_delete_project(user, project)`, appliquées dans `get_queryset()`,
    `formfield_for_foreignkey()` et `has_*_permission()`. Ordre des contrôles : utilisateur
    inactif (ou anonyme) → aucun accès ; superuser → accès complet ; sinon rôle lu en base à
    chaque appel.
  * **Permissions Django et rôles se combinent (ET)** (décidé le 2026-12-12) : la permission
    Django du modèle (`projects.view_project`, `change_project`…) ouvre le **module** (menu,
    listes) ; le rôle décide **quels projets** et quelles actions. `permissions.py` ne lit que
    les rôles (ni permission Django, ni `is_staff`, contrôlé par `admin_view`) ; l'admin
    combine les deux, par exemple `has_change_permission(request, obj)` = permission
    `change_project` **et** `can_edit_project`. Un staff titulaire de `view_project` sans
    adhésion voit une liste vide.
* **Fournitures, budget & pont inventaire (`supplies.py`)** :
  * `create_supply(**fields) -> SupplyItem` : seul chemin de création d'une fourniture
    (comme `create_item` d'`inventory`) ; dans `transaction.atomic()`, complète `project`
    depuis `task` et `name` depuis `inventory_item.name` quand ils sont omis (une valeur
    donnée n'est jamais remplacée), puis `full_clean()` avant l'écriture ; aucun contrôle de
    droits. Le remplissage n'est pas dans le modèle : le formulaire d'admin refuserait un
    champ obligatoire vide avant toute validation du modèle, et `objects.create()` ne passe
    pas par `full_clean()`. Refuse `status = TAKEN_FROM_STOCK`
    (`TAKEN_FROM_STOCK_RESERVED_MESSAGE`, sous `status`).
  * **`TAKEN_FROM_STOCK` est réservé à `consume_supply_from_inventory()`** (décidé le
    2026-12-12) : posé à la main, le stock ne baisserait pas et le prélèvement serait ensuite
    refusé comme « déjà fait ». Ni `create_supply()` ni l'admin ne le posent ou ne le
    retirent ; une fourniture prise dans un stock que Folio ne suit pas passe en `RECEIVED`
    avec un prix de `0.00` (même total). Pas de règle dans le modèle : `clean()` ne peut pas
    distinguer un prélèvement d'une saisie.
  * `effective_unit_price` = `actual_unit_price` sinon `estimated_unit_price` sinon
    `Decimal("0.00")`.
  * `line_total` = `(quantity * effective_unit_price).quantize(Decimal("0.01"),
    ROUND_HALF_UP)` (`0.00` si `TAKEN_FROM_STOCK` sans prix saisi).
  * Totaux par projet : `total_to_buy`, `total_ordered`, `total_acquired` (`RECEIVED` +
    `TAKEN_FROM_STOCK`), `grand_total` (= somme des trois, donc de toutes les lignes),
    `budget_remaining` (= `budget_limit - grand_total`, **négatif** en cas de dépassement),
    `is_over_budget` (`grand_total > budget_limit`, égalité sans dépassement) ; ces deux
    derniers valent `None` sans `budget_limit`. Sommes calculées en Python sur les colonnes.
  * `consume_supply_from_inventory(supply_item_id, user) -> SupplyItem` : dans
    `transaction.atomic()`, vérifie `inventory_item` non nul et `status !=
    TAKEN_FROM_STOCK`, appelle `inventory.services.stock.adjust_stock(item_id=...,
    delta=-quantity, reason="PROJECT_USE", performed_by=user, reference_note=f"Projet :
    {project.name}")`, passe `status = TAKEN_FROM_STOCK` et sauvegarde (laisse remonter
    `InsufficientStockError`). Un article inactif (`is_active=False`) reste prélevable :
    `adjust_stock` ne le contrôle pas et le stock existe physiquement.
* **Journaux (`sessions.py`)** : `log_session(*, project, author, summary, next_step="",
  **fields)` crée le `SessionLog` et met à jour `project.next_action` si `next_step` non vide
  dans `transaction.atomic()`.
* **Dashboard (`dashboard.py`)** : `get_projects_dashboard_context(request)` filtré sur
  `get_accessible_projects(request.user)`.

### 8.3 Interface Unfold (`projects/admin.py`)
* **`ProjectAdmin`** : colonnes nom, catégorie, statut (badge), `next_action`, tâches
  ouvertes (statut autre que `DONE`, par `annotate(Count(..., filter=...))`, ticket 015),
  budget fournitures (`grand_total / budget_limit`, ticket 017 : `project_supply_totals` par
  ligne ferait une requête par projet ; fournitures lues par `prefetch_related("supplies")`
  et sommées en Python par `line_total`, jamais par une somme SQL) ; inlines
  `ProjectMembershipInline` (éditable par `OWNER` uniquement) et `ExternalLinkInline` ;
  `autocomplete_fields = ["documents"]`. Les changements de rôle et les retraits de
  `ProjectMembershipInline` passent par `change_member_role()` / `remove_member()` (dans
  `save_formset()`) : un enregistrement direct du formset contournerait la protection du
  dernier `OWNER`, qui ne vit que dans les services (décidé le 2026-12-12).
* **`TaskAdmin`** : filtres (`project`, `status`, `duration_bucket`, `energy_level`,
  `priority`, `assignee`) ; actions en masse **« Marquer comme terminée »**, **« Passer en En
  cours »**, **« Passer en En attente »** ; `autocomplete_fields = ["documents"]`.
* **`SupplyItemAdmin`** : ajout par `create_supply()` (`project` et `name` facultatifs dans
  le formulaire d'ajout, complétés par le service), appelé à la fin de la validation du
  formulaire d'ajout (`SupplyItemCreationForm._post_clean`, dans l'`atomic()` de la vue) et non
  dans `save_model`, pour qu'un refus du service s'affiche dans le formulaire ; `autocomplete_fields = ["inventory_item"]` ; colonnes `project`,
  `name`, `quantity` + `unit`, `status`, stock disponible dans l'inventaire lié, fournisseur
  (lien cliquable), total calculé ; actions en masse **« Prélever dans l'inventaire
  (Stock) »**, **« Marquer comme Commandé »**, **« Marquer comme Reçu »**. Le champ `status`
  du formulaire ne propose pas `TAKEN_FROM_STOCK` et passe en lecture seule une fois ce
  statut atteint, comme `inventory_item` (le prélèvement enregistré désigne cet article) ;
  les deux actions « Marquer comme… » ignorent ces lignes avec un avertissement (section
  8.2). L'action « Prélever » exige en plus `inventory.change_inventoryitem` : elle écrit
  un mouvement de stock dans `inventory` (même motif que `has_attach_permission` de
  `budget`, qui exige les permissions des deux apps).
* **`SessionLogAdmin`**, **`ProjectDecisionAdmin`**, **`ExternalLinkAdmin`**,
  **`ProjectCategoryAdmin`**, **`LinkTypeAdmin`**.
* **Objets rattachés à un projet** (`Task`, `SessionLog`, `ProjectDecision`, `ExternalLink`,
  `SupplyItem`) : `project` en lecture seule dès que l'objet existe (ticket 017). Déplacer
  une tâche laisserait ses liens et fournitures dans l'ancien projet, sans que leur
  `clean()` soit rejoué.
* **Section Dashboard Projets (4 blocs)** (ticket 018 pour les données) ; chaque bloc exige en
  plus la permission `view` ou `change` de son modèle (`task`, `supplyitem`, `sessionlog`),
  sinon il vaut `None`, sans requête sur la table :
  1. Cartes **« Projets actifs »** (`ACTIVE`) : catégorie, `next_action`, dernière session,
     progression `X / Y`, alerte `is_over_budget` ou fournitures `TO_BUY`.
  2. Bloc **« Que faire maintenant ? »** : filtres
     `?duration=15M|30M|1H|2H_PLUS&energy=LOW|MEDIUM|HIGH&mine=1` sur tâches
     `TODO`/`IN_PROGRESS`.
  3. Bloc **« Courses & Fournitures à acheter »** : synthèse `SupplyItem(TO_BUY)` des projets
     actifs en indiquant si l'article lié est déjà disponible en stock dans `inventory`.
  4. Bloc **« En attente (`WAITING`) »** : liste compacte avec `waiting_reason`.

### 8.4 Hors-périmètre V1 (`projects`), tests & file `tasks/queue/`
* **Hors-périmètre** : synchronisation API GitHub/Forgejo et webhooks ; vue Kanban
  drag-and-drop ; imputation automatique d'un `SupplyItem` vers `budget.Transaction` ;
  notifications push/e-mail ; chronomètre ou Gantt.
* **Tests à couvrir (`projects/tests/`)** : matrice complète de permissions et cloisonnement
  admin/dashboard ; protection du dernier `OWNER` ; validations `clean()` (assignee hors
  projet, tâche d'un autre projet) ; automatisations (`OWNER` auto, `SessionLog.next_step`
  -> `next_action`, `completed_at`) ; calculs `Decimal` `SupplyItem` et
  `consume_supply_from_inventory()` (succès + rejet `InsufficientStockError`).
* **Tickets** : `docs/ROADMAP.md`, tickets 009 à 020.

---

## 9. Unification de l'interface Django Unfold (`folio`)

* **Menu latéral (`UNFOLD["SIDEBAR"]["navigation"]`)** :
  1. *Vue d'ensemble* (Tableau de bord)
  2. *Finances (Folio)* (`budget`)
  3. *Coffre documentaire* (`documents`)
  4. *(Extension 1)* *Inventaire & Stock* (`inventory`)
  5. *(Extension 2)* *Projets & Chantiers* (`projects`)
  6. *Administration* (`accounts`, paramètres)

  En place depuis le 2026-12-09 (`config/navigation.py`, nommé par son chemin d'import dans
  `UNFOLD["SIDEBAR"]["navigation"]`) : groupes 1, 2, 3 et 6 ; *Finances* liste aussi la page
  « Nouveau virement interne ». Chaque entrée n'est montrée qu'aux utilisateurs qui peuvent
  ouvrir sa page. Groupe 4 en place depuis le 2026-12-11 : Articles, Inventaires, Catégories
  d'articles. Groupe 5 en place depuis le 2026-12-12 (ticket 015) : Projets, Catégories de
  projets, Types de liens ; Tâches, Journal de séances, Décisions et Liens externes ajoutés
  après Projets le 2026-12-13 (ticket 016).
* **Dashboard modulaire (`UNFOLD["DASHBOARD_CALLBACK"]`)** : assemble
  `get_budget_dashboard_context(request)`, puis à terme
  `get_inventory_dashboard_context(request)` et `get_projects_dashboard_context(request)`
  dans un template organisé en onglets par domaine (**Finances** actif par défaut).

  Callback en place depuis le 2026-12-09 : `config/dashboard.py` (`dashboard_callback`), seul
  module de `config/` qui importe une app, puisqu'il les assemble. Onglets Finances /
  Inventaire en place depuis le 2026-12-11 (ticket 007), onglet Projets depuis le 2026-12-13
  (ticket 019).

  Onglets (décidé le 2026-12-11) : **choisis par le serveur** (`?tab=<nom>`), une seule partie
  rendue par page, sans JavaScript. `config/dashboard.py` assemble les parties, puis construit
  `tabs_list` (un onglet par partie présente dans le contexte, donc déjà filtrée par les
  permissions de chaque app) et `active_tab` ; `?tab=` absent, inconnu ou sans droit → premier
  onglet disponible (Finances s'il existe). Chaque lien d'onglet garde la requête en cours et ne
  change que `tab` (`?period=`, `?inventory=`, `?duration=`, `?energy=` et `?mine=`
  conservés). Rendu par le gabarit
  `unfold/helpers/tab_list.html` d'Unfold (gabarit interne, version bornée `<0.113`) ; aucune
  partie → tableau de bord par défaut d'Unfold. Un formulaire GET d'une partie autre que la
  première porte un champ caché `tab` ; ceux des Finances, onglet par défaut, n'en ont pas
  besoin.

---

## 10. Points ouverts

Les quatre points relevés à l'import (liaison `Transaction.documents`, `svg`, validateur de
période partagé, fichiers orphelins) ont été tranchés le 2026-12-08 : voir le journal
(section 11) et celui de `docs/SPEC.md`.

Les points n° 1 (`ProjectMembership.user` en `CASCADE`) et n° 2 (`budget_limit` négatif),
relevés à la revue du ticket 009, ont été tranchés le 2026-12-12 et seront appliqués par le
ticket 011 : voir le journal (section 11) et la section 8.1.

Le point n° 3 (responsable d'une tâche qui quitte le projet), relevé à la relecture du ticket
011, a été tranché le 2026-12-12 et appliqué par le ticket 015 : voir le journal
(section 11) et la section 8.1 (`ProjectMembership`).

---

## 11. Journal

| Date | Décision | Raison |
|---|---|---|
| 2026-12-08 | Document maître importé dans `docs/ARCHITECTURE_MASTER.md` | Passage de Folio à une suite en monolithe modulaire (`accounts` → `documents` → `budget` / `inventory` → `projects`) |
| 2026-12-08 | Section 2 : Python 3.12+ / Django 5.x remplacés par **Python 3.15 / Django 6.x** ; outil de sauvegarde renvoyé au point ouvert n° 7 de `docs/SPEC.md` | Décisions déjà prises dans `docs/SPEC.md` (Django 5.x ne prend pas en charge Python 3.15 ; CLI `sqlite3` absent) |
| 2026-12-09 | Section 9 : menu latéral écrit dans `config/navigation.py` (groupes Vue d'ensemble, Finances, Coffre documentaire, Administration ; extensions absentes) | Unfold remplace tout son menu automatique dès qu'une entrée est déclarée : l'entrée « Nouveau virement interne » (ROADMAP section 13) imposait le menu complet |
| 2026-12-08 | Section 6 (`budget`) **condensée** en un renvoi à `docs/SPEC.md` et la liste des changements | Le texte importé recopiait une version antérieure de la spec : `HouseholdMember.user` en `CASCADE` (décidé : `PROTECT`), `Transaction.recurring_expense` en `SET_NULL` (décidé : `PROTECT`), `Transaction.members` sans table `TransactionMember`. Une seule source évite les contradictions |
| 2026-12-08 | Section 10 du texte importé (« Consignes immédiates pour Claude Code ») non reprise ; remplacée par les points ouverts | Consignes ponctuelles de la session d'import, exécutées ce jour |
| 2026-12-08 | Section 8.1 : précision que `ForeignKey(User)` désigne `settings.AUTH_USER_MODEL` | Convention du projet (`CLAUDE.md`) |
| 2026-12-08 | Liaison `Transaction.documents` par une table explicite `TransactionDocument` (section 6 précisée) | Décision tracée dans le journal de `docs/SPEC.md` (point ouvert n° 8) |
| 2026-12-08 | **`svg` retiré** des extensions autorisées (section 5.1) | Un SVG peut contenir du JavaScript qui, servi depuis le domaine de l'admin, s'exécuterait avec la session de l'utilisateur |
| 2026-12-08 | **`validate_period` déplacé dans `common/validators.py`** (paquet sans modèle), importé par `documents` et `budget` (section 5.1) | `documents` ne peut pas importer `budget` ; aucune migration, Django sérialisant le validateur par sa valeur |
| 2026-12-08 | **Fichiers orphelins acceptés en V1** (section 5.1) | Simplicité ; volume négligeable pour un foyer |
| 2026-12-08 | Section 10 (points ouverts) condensée en un renvoi au journal | Les quatre points sont tranchés |
| 2026-12-08 | `document_upload_path` précisé (section 5.1) : nom d'origine abandonné, extension en minuscules, `period` revalidée avant de former le chemin | Le nom d'origine peut contenir des données personnelles ; une période non validée (insertion par `objects.create()`) ne doit jamais devenir un nom de dossier |
| 2026-12-08 | Service **`create_document`** ajouté à la section 5.2 (`documents/services/documents.py`) | Contrat 3.2 : `budget` ne peut pas écrire `Document` lui-même ; `objects.create()` ne lançant pas les validateurs de champ, la validation complète doit précéder l'écriture du fichier |
| 2026-12-08 | `build_documents_zip` précisé (section 5.2) : `slugify` du titre avec repli `document`, ordre `uploaded_at` puis `pk`, premier suffixe libre, période revalidée, fichier manquant refusé, date de dépôt sur les entrées | Noms sûrs à l'extraction (pas de *zip slip*), export reproductible, dossier de preuve jamais incomplet sans avertissement |
| 2026-12-08 | `DocumentAdmin` précisé (section 5.3) : déposant fixé à la création seulement et en lecture seule, étiquettes en autocomplétion, action ZIP avec la permission « voir » et erreur affichée en message, pas d'appel à `create_document` | Le déposant est une trace, pas une donnée éditable ; un export ne modifie rien ; le chemin standard de l'admin valide déjà complètement |
| 2026-12-09 | Dashboard modulaire (section 9) : callback `config/dashboard.py`, onglets reportés à l'arrivée de `inventory` | Un seul onglet n'apporte rien ; le callback les assemblera sans changer la partie `budget` |
| 2026-12-09 | Section 2 : **médias privés** servis par `config/views.py` (`serve_protected_media`, `FileResponse` en `inline`, chemin hors de `MEDIA_ROOT` → 404) derrière `admin.site.admin_view` : utilisateur actif et `is_staff`, redirection vers la connexion puis retour au fichier ; pas de permission par app | Le coffre contient des documents personnels : `static()` (seulement avec `DEBUG`) et WhiteNoise servent à tout le monde, et aucun serveur web ne précède Django. L'admin est la seule interface, donc « connecté » = staff ; une permission par app (`documents.view_document` selon le sous-dossier) n'apporte rien à deux utilisateurs et reste possible sans changer d'URL |
| 2026-12-10 | Sections 7.4 et 8.4 : listes de tickets **remplacées par un renvoi à `docs/ROADMAP.md`**. Les 4 tickets `inventory` deviennent 8 et les 4 tickets `projects` 12, numérotés en continu ; `StockMovement` passe du ticket 001 au 002, avec `adjust_stock()` | Chaque ticket doit se relire en 5 à 10 minutes ; `run_queue.py` nomme la branche d'après le fichier, deux tickets `001` se gêneraient ; une seule source pour le découpage |
| 2026-12-10 | Section 7.2 : `InsufficientStockError` hérite de **`ValidationError`** (et non d'`Exception`) | Convention du projet : une erreur métier s'affiche telle quelle dans l'admin |
| 2026-12-10 | Section 7.1 : `StockMovement.item` en **`PROTECT`** (et non `CASCADE`) ; champ **`is_active`** ajouté à `InventoryItem` | L'historique ne s'efface jamais par accident ; l'admin, où les mouvements sont en lecture seule, refuserait déjà cette suppression. `is_active` permet de masquer un article devenu non supprimable |
| 2026-12-11 | Section 7.2 : `bin_prefix` de `search_inventory()` filtre par **segments entiers** (et non par simple `istartswith`) | `A-4` trouvait aussi `A-40-1`, qui est un autre bac |
| 2026-12-11 | Sections 7.2 et 7.3 : page **« Ajuster le stock »** (quantité libre, note) et service **`set_stock`** ajoutés au ticket 005 | Les actions ±1 unité ne permettent ni d'enregistrer un lot (100 vis), ni de corriger le stock après un comptage |
| 2026-12-11 | Section 9 : onglets du tableau de bord **choisis par le serveur** (`?tab=`, gabarit `tab_list.html` d'Unfold, une partie rendue par page), et non par Alpine.js côté navigateur | L'état reste dans l'URL comme `?period=` et `?inventory=` (retour, favoris, envoi d'un formulaire GET) ; tout se teste au client de test ; aucun JavaScript à maintenir ; un rechargement est négligeable sur le réseau local |
| 2026-12-11 | Section 7.3 : liens « Stock bas » du tableau de bord limités aux lignes de la répartition et à la carte d'un inventaire choisi | `LowStockFilter` de l'admin compte aussi les articles inactifs et ceux des inventaires inactifs, et l'admin refuse un paramètre d'URL sans filtre : avec « Tous », la liste ouverte contredirait le chiffre de la carte |
| 2026-12-11 | Section 9 : phrase « Pas d'onglet tant que `budget` est la seule partie » remplacée (onglets en place, ticket 007) ; section 7.3 : pas de lien « Stock bas » sur un nombre nul | La phrase était devenue fausse ; un lien vers une liste vide n'apporte rien |
| 2026-12-11 | Ticket 008 : recette de `inventory` clôturée **sans essai dans le navigateur** ; scénario écrit dans `docs/RECETTE_INVENTORY.md`, à dérouler au déploiement sur le home lab | Instance jetable construite et contrôlée, mais inaccessible depuis le poste de l'auteur (tunnel SSH) ; tests automatisés verts et classes CSS du tableau de bord vérifiées ; décision de l'auteur |
| 2026-12-12 | Section 8.2 : **permissions Django et rôles combinés (ET)** ; `permissions.py` ne lit que les rôles (ni permission Django, ni `is_staff`) ; fonctions **`get_role`, `can_view_project` et `can_delete_project` ajoutées** ; ordre inactif → superuser → rôle | Comportement déjà suivi par `budget` et `inventory` (menu et tableaux de bord filtrés par permission Django) et naturel pour l'admin ; un non-membre n'a aucun accès même avec `view_project` ; `has_view_permission(obj)` et la suppression (réservée à l'`OWNER`) ont chacune leur fonction, sans dépendre d'une coïncidence avec `can_manage_members` |
| 2026-12-12 | Section 8.3 : retraits et changements de rôle de `ProjectMembershipInline` par les services | La protection du dernier `OWNER` ne vit que dans `services/projects.py` (ticket 009) |
| 2026-12-12 | Section 10 : titre « (à trancher avant ou pendant le développement de `documents`) » retiré, phrase « Aucun point ouvert » remplacée par deux points ouverts (`ProjectMembership.user` en `CASCADE`, `budget_limit` négatif), à trancher au ticket 011 | Relevés à la revue du ticket 009 ; ils changent des modèles, hors du ticket 010 |
| 2026-12-12 | Point ouvert n° 1 tranché : **`ProjectMembership.user` en `PROTECT`** (section 8.1), ticket 011 | Comme `HouseholdMember.user` : supprimer un compte ne doit jamais laisser un projet sans `OWNER` ; dans un foyer de deux personnes, on désactive un compte ou on le retire d'abord par `remove_member` |
| 2026-12-12 | Point ouvert n° 2 tranché : **`Project.budget_limit >= 0`** par `MinValueValidator(0)` et contrainte `CHECK` (`NULL` = pas de budget, `0` accepté), un seul message (section 8.1), ticket 011 | Même règle que les quantités d'`inventory` ; un budget négatif n'a pas de sens et fausserait `budget_remaining` / `is_over_budget` (ticket 013) |
| 2026-12-12 | Section 8.1 : noms des membres de `duration_bucket` (`MIN_15`…), `priority` et `energy_level` en classes de choix distinctes, tri par défaut de `Task` `["pk"]`, `completed_at` géré dans `save()` (jamais `QuerySet.update()`) | Relecture du brouillon du ticket 011 : `15M` n'est pas un identifiant Python ; libellés français différents (« Basse » / « Faible ») ; les vues des tickets 016 et 018 trient elles-mêmes ; un `update()` n'appelle pas `save()` |
| 2026-12-12 | Section 10 : points n° 1 et 2 remplacés par un renvoi au journal ; **point n° 3 ajouté** (responsable d'une tâche retiré du projet), à trancher avant le ticket 016 | Points tranchés ; le n° 3 apparaît avec `Task.assignee` et touche `remove_member` |
| 2026-12-12 | Section 8.1 : tri par défaut de `SessionLog` `["-date", "-pk"]`, de `ProjectDecision` et `ExternalLink` `["pk"]` ; section 8.2 : signature de `log_session` avec `next_step=""` nommé | Relecture du brouillon du ticket 012 : un journal se lit du plus récent au plus ancien (« dernière session » du tableau de bord, ticket 018), les autres vues trient elles-mêmes comme pour `Task` ; le comportement du service dépend de `next_step`, facultatif, qui doit se lire dans la signature |
| 2026-12-12 | Section 8.1 : **`SessionLog.duration_minutes >= 1`** par `MinValueValidator(1)` et contrainte `CHECK` (`NULL` = durée non notée, `0` refusé), un seul message | Une séance journalisée est passée et a toujours une durée ; `0` doublerait le sens de `NULL` et passerait inaperçu dans une somme du temps passé |
| 2026-12-12 | Section 8.1 : **`LinkType` devient un modèle** (`name` unique, `is_active`, tri par nom) au lieu d'une classe de choix ; `ExternalLink.link_type` passe de `CharField` (défaut `OTHER`) à `ForeignKey(LinkType)` facultative en `PROTECT` (vide = non classé), sans type pré-rempli ; section 8.3 : `LinkTypeAdmin` ajouté. Choix de l'auteur à la relecture du ticket 012, avant la fusion (migration 0003 regénérée) | Aucun code ne dépend d'un type de lien : c'est une donnée, comme `ProjectCategory`, que le foyer complète depuis l'admin sans migration. `PROTECT` : supprimer un type ne doit ni effacer ni déclasser des liens. Le défaut « Autre » supposerait une ligne présente dans toute base ; le champ vide joue ce rôle |
| 2026-12-12 | Section 8.1 : **validation de `SupplyItem` par validateurs de champ et contraintes `CHECK`** (`quantity > 0`, prix `NULL` ou `>= 0`, noms des contraintes et des messages fixés) au lieu de `clean()`, qui ne garde que la tâche d'un autre projet ; tri par défaut `["pk"]` | Relecture du brouillon du ticket 013 : même règle que `Project.budget_limit` et `SessionLog.duration_minutes` ; l'erreur s'affiche sous le champ et la base refuse aussi un `update()` |
| 2026-12-12 | Sections 8.1, 8.2 et 8.3 : **remplissage de `project` (depuis `task`) et de `name` (depuis `inventory_item`) déplacé du modèle vers le service `create_supply()`**, seul chemin de création ; `SupplyItemAdmin` l'appelle à l'ajout | Dans `clean()`, le remplissage arriverait après le refus du champ obligatoire vide par `full_clean()` ; dans l'admin, le formulaire refuse ce champ avant même le modèle ; `objects.create()` ne valide rien. Motif déjà suivi par `create_item` et `create_project` |
| 2026-12-12 | Section 8.2 : **`grand_total`** = somme de toutes les lignes, **`budget_remaining`** = `budget_limit - grand_total`, négatif en cas de dépassement, **`is_over_budget`** strict ; `None` sans budget | Définitions laissées implicites, relevées à la relecture du brouillon du ticket 013 ; un reste négatif dit de combien le budget est dépassé |
| 2026-12-12 | Sections 8.2 et 8.3 : **`TAKEN_FROM_STOCK` réservé à `consume_supply_from_inventory()`** (option B) : `create_supply()` le refuse (`TAKEN_FROM_STOCK_RESERVED_MESSAGE`, ticket 014), le formulaire d'admin ne le propose pas et le verrouille une fois atteint, les actions « Marquer comme… » ignorent ces lignes (ticket 017) ; article inactif prélevable | Relevé à la revue du ticket 013 : posé à la main, le statut laisserait le stock inchangé et ferait refuser le prélèvement ; le retirer à la main laisserait un stock baissé sans fourniture prélevée. Un stock non suivi se note en `RECEIVED` à `0.00` (même total) |
| 2026-12-12 | Point ouvert n° 3 tranché (piste A) : **`remove_member()` vide `assignee` des tâches du projet confiées au membre retiré**, dans le même `atomic()` (section 8.1), appliqué par le ticket 015 ; section 10 : point remplacé par un renvoi au journal. Texte supprimé de la section 10 : « `remove_member` ne touche pas aux tâches, et `Task.assignee` désigne alors un non-membre ; `Task.clean()` refusera ensuite tout enregistrement de la tâche tant que le responsable n'est pas changé. Pistes : vider `assignee` des tâches du projet dans `remove_member` (même `atomic()`), ou refuser le retrait tant que des tâches lui sont assignées. À trancher avant le ticket 016 » | Décision avancée du ticket 016 au ticket 015 à la revue du ticket 014 : l'inline des adhésions (015) rend `remove_member` accessible depuis l'interface. `assignee` est déjà facultatif (`SET_NULL`) : une tâche sans responsable reste valide et visible, alors qu'un refus de retrait obligerait à réaffecter chaque tâche d'abord, une gêne pour un foyer de deux personnes |
| 2026-12-12 | Section 8.3 : colonne **« tâches ouvertes »** de `ProjectAdmin` (statut autre que `DONE`) au ticket 015, colonne **« budget fournitures »** au ticket 017 | Revue du brouillon du ticket 015 : le compte se fait par une annotation (nombre de requêtes constant) ; les totaux de fournitures, calculés en Python par `project_supply_totals`, coûteraient une requête par projet et seront regroupés avec l'admin des fournitures |
| 2026-12-13 | Section 8.3 : **`project` en lecture seule à la modification** des objets rattachés à un projet (`ProjectChildAdminMixin`), appliqué par le ticket 017 | Relevé à la revue du ticket 016 : un `EDITOR` de deux projets pouvait déplacer une tâche, et ses `ExternalLink` (puis `SupplyItem`) pointaient alors vers une tâche d'un autre projet, ce que leur `clean()` interdit, sans message |
| 2026-12-13 | Section 8.3 : **« Prélever dans l'inventaire » exige aussi `inventory.change_inventoryitem`** ; **`inventory_item` en lecture seule** une fois la fourniture `TAKEN_FROM_STOCK` (`quantity` reste modifiable). Choix de l'auteur à la revue du ticket 016 | L'action écrit un mouvement de stock dans une autre app : les permissions des deux apps, comme pour les justificatifs de `budget`. Changer d'article après le prélèvement ferait désigner à la fourniture un article dont le stock n'a pas baissé |
| 2026-12-13 | Section 8.3 : colonne **« budget fournitures »** calculée en Python (`prefetch_related("supplies")` puis `line_total`), pas par une annotation SQL | Relecture du brouillon du ticket 017 : sous SQLite, une somme SQL de `quantity × prix` passe par des flottants, et l'arrondi ligne par ligne de `line_total` n'y est pas reproductible ; une requête de plus, fixe, garde le nombre de requêtes constant |
| 2026-12-13 | Section 8.3 : **`create_supply()` appelé dans `SupplyItemCreationForm._post_clean`**, et non dans `SupplyItemAdmin.save_model` comme le prévoyait le ticket 017 ; `save_model` n'écrit rien à l'ajout. Écart de l'agent, accepté à la revue du ticket 017 | L'admin n'appelle `save_model` qu'une fois le formulaire valide : un refus du service (ni projet ni tâche, ni nom ni article) y donnerait une erreur 500. En fin de validation, l'erreur s'affiche sous son champ et l'`atomic()` de la vue annule l'écriture. Recopier les contrôles dans le formulaire dupliquerait la déduction de `project` et `name`, qui appartient au service. Limite : valider le formulaire écrit en base ; un inline ajouté à `SupplyItemAdmin` casserait la garantie (inline invalide → page réaffichée sans exception, fourniture gardée) |
| 2026-12-13 | Section 8.3 : **permissions par bloc du tableau de bord Projets** (permission `view` ou `change` de `task`, `supplyitem`, `sessionlog`, sinon bloc ou champ de carte à `None` sans requête) ; tri des tâches par **rang de priorité explicite** ; bloc « Que faire maintenant ? » limité aux projets `ACTIVE`. Pour le ticket 018 | Relecture du brouillon du ticket 018 : la règle « permission Django ET rôle » (section 8.2) vaut aussi pour le tableau de bord, comme `can_view_movements` d'`inventory` ; `priority` est une chaîne, un tri alphabétique donnerait `MEDIUM`, `LOW`, `HIGH` |
| 2026-12-13 | Ticket 020 : recette de `projects` **ignorée**, sans scénario écrit ; l'extension sera essayée directement au déploiement sur le home lab | Choix de l'auteur : l'instance jetable du poste de développement est malcommode à ouvrir depuis son réseau (déjà constaté au ticket 008) ; tout ce que la recette vérifierait (cloisonnement, dernier `OWNER`, prélèvement, onglet Projets) est couvert par les tests automatisés |
