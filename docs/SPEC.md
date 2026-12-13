# Cahier des Charges V1 — Grand Livre, Budget Foyer & Coffre Documentaire (Django + Django Unfold)

## 1. Contexte et Objectifs

Créer une application web **auto-hébergée** (serveur personnel Linux / Docker derrière Tailscale) pour suivre les comptes bancaires, l'épargne, les charges mensuelles et les justificatifs financiers d'un foyer de 2 personnes.

### Principes directeurs de la V1
1. **Grand livre immuable (*append-only*)** : toute évolution de solde passe exclusivement par la table `Transaction` (jamais de `UPDATE` ni de `DELETE`, corrections par contre-passation).
2. **Soldes 100 % calculés** : aucun solde n'est stocké en dur sur les comptes. Le solde initial d'un compte avant déploiement est une transaction `OPENING_BALANCE`.
3. **Virements internes natifs** : gestion propre des mouvements entre comptes courants, compte joint et épargne/investissement (livrets d'épargne, compte-titres) sans fausser les dépenses ni les revenus.
4. **Alerte d'approvisionnement en temps réel** : comparaison directe entre le **solde actuel** de chaque compte et ses **charges fixes restant à payer** sur la période en cours, avec alerte visuelle si le solde est insuffisant.
5. **Dossier de preuve bancaire** : les justificatifs (quittances de loyer, factures, tickets, fiches de paie, avis d'imposition, relevés bancaires, bail) sont stockés dans le coffre documentaire partagé, l'app `documents` (`docs/ARCHITECTURE_MASTER.md` section 5), avec export `.zip` en un clic ; `budget` les rattache à ses transactions, comptes et membres.
6. **Interface unique Django Unfold** : pas de frontend custom ni de vue mobile dédiée en V1.
7. **Aucune donnée personnelle en seed** : toutes les vraies données seront saisies manuellement après déploiement. Des données fictives ne servent que dans les tests automatisés.
8. **Délai cible** : V1 complète, testée et dockerisée en **1 à 2 soirées**.

---

## 2. Stack Technique et Conventions

* **Python 3.15** (version de la machine de développement, reprise dans l'image Docker), gestion des dépendances via **Poetry** (`virtualenvs.in-project = true`).
* **Django 6.x** + **Django Unfold** (thème admin, KPI, filtres, actions en masse).
* **Monolithe modulaire** : `budget` est une app de la suite `folio` ; découpage, graphe de dépendances (`accounts` → `documents` → `budget`) et contrats inter-apps dans `docs/ARCHITECTURE_MASTER.md`.
* **Modèle utilisateur personnalisé** : app `accounts`, `User(AbstractUser)` vide, `AUTH_USER_MODEL = "accounts.User"` déclaré avant la première migration.
* **Base de données** : **SQLite** configuré en mode **WAL** (`PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;`), avec un script de sauvegarde à chaud `scripts/backup_db.sh` lancé sur l'hôte : copie de la base par l'API de sauvegarde en ligne de SQLite (`sqlite3.Connection.backup()` de Python, dans le conteneur en marche, copie vérifiée par `PRAGMA integrity_check`) puis archive `tar` non compressée de `media/`, transmises par la sortie standard de `compose exec -T` dans `backups/<date>_<heure>/` (`db.sqlite3`, `media.tar`). Restauration par `scripts/restore_backup.sh <dossier>`, dans des volumes vides seulement : un conteneur temporaire du service y extrait `media.tar`, puis écrit la base, contrôlée avant d'être mise en place.
* **Déploiement** : `Dockerfile` + `docker-compose.yml` (Gunicorn + WhiteNoise, volumes persistants pour SQLite et `media/`). Gunicorn est configuré par `gunicorn.conf.py` (écoute locale par défaut, `GUNICORN_BIND` / `GUNICORN_WORKERS`) ; WhiteNoise sert les statiques compressés en gzip, sans manifeste (noms non hachés). Image construite sur `python:3.15-slim-trixie` en deux temps (Poetry dans l'étape de construction seulement, `.venv` recopié dans l'image finale), utilisateur non root `folio` (UID 1000), `collectstatic` à la construction, `migrate` au démarrage ; base dans `/data/db/db.sqlite3` (dossier entier pour les fichiers `-wal` / `-shm`) et fichiers dans `/data/media`, deux volumes ; `.dockerignore` écarte `.env`, la base, `media/` et `.venv/` du contexte de construction. `docker-compose.yml` : projet nommé `folio` (volumes nommés `folio_db` et `folio_media`, pas de dossiers de l'hôte), `.env` lu par `env_file`, port publié sur `127.0.0.1` par défaut (`FOLIO_HOST` / `FOLIO_PORT`) et atteint par `tailscale serve` (HTTPS), `restart: unless-stopped`.
* **Conventions** :
  * **Code, noms de modèles/champs, docstrings, commentaires et tests strictement en anglais.**
  * **Interface utilisateur (`verbose_name`, libellés, menus, messages) en français.**
  * **Précision financière obligatoire** : `DecimalField(max_digits=10, decimal_places=2)` et `decimal.Decimal` (`ROUND_HALF_UP`). **Aucun `FloatField` ni `float`.**
  * **Séparation métier** : toute la logique de création de transactions, contre-passations, virements, calculs de soldes, prorata, alertes et exports vit dans `budget/services/`.

---

## 3. Modèle de Données (App `budget` — 8 tables)

*(Le modèle utilisateur `accounts.User` et le coffre `documents.Document` vivent dans des apps séparées, hors de ces 8 tables : voir section 2 et `docs/ARCHITECTURE_MASTER.md`. Les liens vers `documents.Document` sont des `ManyToManyField` déclarés côté `budget`.)*

### 3.1 `HouseholdMember`
Profil léger rattaché obligatoirement à un utilisateur Django (pas de champ `name` : l'affichage utilise `user.first_name` ou `user.username`).
* `user` (`OneToOneField(settings.AUTH_USER_MODEL)`, on_delete=`PROTECT` — un utilisateur lié à un membre ne peut pas être supprimé)
* `is_active` (`BooleanField`, default=`True` — un membre qui quitte le foyer est désactivé, jamais supprimé ; la suppression d'un membre cité dans une transaction est de toute façon refusée, voir `TransactionMember` en 3.5)
* `documents` (`ManyToManyField("documents.Document")`, blank=`True`, related_name=`"household_members"` — ex. fiches de paie, avis d'imposition, contrats)
* `__str__()` : retourne `self.user.first_name or self.user.username`.

### 3.2 `ExpenseCategory` & `IncomeType`
* **`ExpenseCategory`** : `name` (`CharField`, unique), `is_active` (`BooleanField`, default=`True`).
* **`IncomeType`** : `name` (`CharField`, unique), `is_active` (`BooleanField`, default=`True`).

### 3.3 `BankAccount`
Aucun solde stocké en base.
* `bank_name` (`CharField` — ex. `"Banque A"`, `"Banque B"`, `"Banque en ligne"`, `"Courtier"`)
* `name` (`CharField` — ex. `"Compte Joint"`, `"Compte Courant"`, `"Livret d'épargne"`)
* `account_type` (`CharField`, choices : `CHECKING`, `JOINT`, `SAVINGS`, `INVESTMENT`)
* `owners` (`ManyToManyField(HouseholdMember)`)
* `documents` (`ManyToManyField("documents.Document")`, blank=`True`, related_name=`"bank_accounts"` — ex. relevés mensuels globaux, RIB, attestations d'épargne)
* `is_active` (`BooleanField`, default=`True`)
* `__str__()` : `f"{self.bank_name} - {self.name}"`.

### 3.4 `RecurringExpense`
Catalogue des charges fixes mensuelles (loyer, assurances, abonnements, échéanciers).
* `label` (`CharField`)
* `amount` (`DecimalField(max_digits=10, decimal_places=2)` — valeur **positive** représentant le montant mensuel habituel, ex. `600.00`)
* `category` (`ForeignKey(ExpenseCategory)`, on_delete=`PROTECT`)
* `day_of_month` (`PositiveSmallIntegerField`, 1..31)
* `members` (`ManyToManyField(HouseholdMember)` — payeur unique ou multiple pour répartition au prorata)
* `account` (`ForeignKey(BankAccount)`, on_delete=`PROTECT`)
* `start_date` (`DateField`, null=`True`, blank=`True`)
* `end_date` (`DateField`, null=`True`, blank=`True` — ex. fin d'un remboursement)
* `is_active` (`BooleanField`, default=`True`)
* `notes` (`TextField`, blank=`True`)

Les règles `amount > 0`, `1 ≤ day_of_month ≤ 31` et `start_date ≤ end_date` (si les deux dates sont renseignées) sont vérifiées par des validateurs de champ (erreur affichée dans l'admin) **et** par des contraintes `CHECK` en base (qui protègent aussi `objects.create()`, qui n'appelle pas `full_clean()`).

### 3.5 `Transaction` (Grand Livre Immuable)
Journal unique de tous les mouvements réels sur les comptes.
* `date` (`DateField` — date bancaire réelle de l'opération)
* `period` (`CharField(max_length=7)` — format `YYYY-MM`, indexé ; pré-rempli automatiquement depuis `date` si omis, mais modifiable à la création pour imputer par exemple un salaire reçu le 30/12 sur la période `2027-01`)
* `label` (`CharField`)
* `amount` (`DecimalField(max_digits=10, decimal_places=2)` — **montant signé** : positif = crédit sur le compte, négatif = débit sur le compte)
* `transaction_type` (`CharField`, choices) :
  * `OPENING_BALANCE` : solde initial du compte avant utilisation de l'app (`amount` positif, nul ou négatif)
  * `INCOME` : entrée d'argent (`amount > 0`)
  * `EXPENSE_FIXED` : charge fixe payée (`amount < 0`)
  * `EXPENSE_VARIABLE` : dépense courante (`amount < 0`)
  * `INTERNAL_TRANSFER` : jambe d'un virement interne (`amount != 0`, créé par paire `-X` / `+X`)
  * `REVERSAL` : contre-passation annulant une transaction erronée (`amount == -reversed_transaction.amount`)
* `account` (`ForeignKey(BankAccount)`, on_delete=`PROTECT`, related_name=`"transactions"`)
* `category` (`ForeignKey(ExpenseCategory)`, null=`True`, blank=`True`, on_delete=`PROTECT`)
* `income_type` (`ForeignKey(IncomeType)`, null=`True`, blank=`True`, on_delete=`PROTECT`)
* `members` (`ManyToManyField(HouseholdMember)`, blank=`True`, `through="TransactionMember"` — table de liaison explicite, voir plus bas)
* `recurring_expense` (`ForeignKey(RecurringExpense)`, null=`True`, blank=`True`, on_delete=`PROTECT` — une charge déjà pointée se retire par `is_active=False` ou `end_date`)
* `transfer_group_id` (`UUIDField`, null=`True`, blank=`True`, db_index=`True` — identique sur les deux jambes d'un virement interne)
* `reversed_transaction` (`OneToOneField("self")`, null=`True`, blank=`True`, on_delete=`PROTECT`, related_name=`"reversal"`)
* `documents` (`ManyToManyField("documents.Document")`, blank=`True`, `through="TransactionDocument"`, related_name=`"transactions"` — justificatifs rattachés à tout moment, sans jamais appeler `Transaction.save()` ; table de liaison explicite, voir plus bas)
* `notes` (`TextField`, blank=`True`)
* `created_at` (`DateTimeField`, auto_now_add=`True`)

#### Contraintes strictes sur `Transaction`
1. **Immutabilité totale** :
   * Interdire toute modification (`save()` lève `ValidationError` si l'instance est déjà enregistrée, `_state.adding` faux) et toute suppression (`delete()` lève `ValidationError`). À l'insertion, `save()` appelle `full_clean()` (donc `objects.create()` est validé) et force un `INSERT` (`force_insert=True`), pour qu'une instance portant la clé d'une ligne existante ne puisse pas l'écraser.
   * Surcharger un `TransactionQuerySet` custom pour bloquer également `.update()` et `.delete()` en masse (ce qui couvre `bulk_update()`), ainsi que `bulk_create()`, qui contourne `save()` et donc la validation. Ce QuerySet sert aussi de manager de base (`Meta.base_manager_name = "objects"`).
   * Toutes les clés étrangères depuis ou vers `Transaction` sont en `PROTECT` : `CASCADE` et `SET_NULL` sont appliqués par Django en SQL direct, hors de tout QuerySet.
   * **Membres (`TransactionMember`)** : table de liaison explicite de `members`, clés `transaction` et `member` en `PROTECT`, couple unique. Ses lignes ne sont ni modifiées ni supprimées (son QuerySet bloque `update()` / `delete()`, donc `.remove()`, `.clear()` et `.set()` avec retrait). Les membres d'une transaction s'écrivent **une seule fois, en un seul appel** (`members.set([...])` à la création) : un ajout est refusé si la transaction a déjà des membres. Faille acceptée : une transaction créée sans membre peut en recevoir une fois plus tard (aucun écran ne le permet).
   * **Justificatifs (`TransactionDocument`)** : table de liaison explicite de `documents`, clés `transaction` et `document` en `PROTECT`, couple unique. Les liens s'ajoutent **à tout moment et en plusieurs fois** (contrairement aux membres), mais ne sont ni modifiés ni supprimés (QuerySet gardé : `update()` / `delete()`, donc `.remove()`, `.clear()` et `.set()` avec retrait, sont refusés). Conséquence acceptée : un document rattaché à une transaction ne peut plus être supprimé du coffre, et un rattachement erroné reste visible.
   * Dans Django Admin : `has_change_permission()` et `has_delete_permission()` retournent `False`.
2. **Correction par contre-passation (`reverse_transaction`)** :
   * Une transaction déjà annulée (vérifié en base dans le bloc `atomic()`, pas par `hasattr(tx, "reversal")` : voir section 4.7) ou de type `REVERSAL` ne peut pas être annulée une seconde fois.
   * Si la transaction fait partie d'un `INTERNAL_TRANSFER` (`transfer_group_id` non nul), la contre-passation annule **les deux jambes** dans un bloc `transaction.atomic()`.
3. **Validation des signes** :
   * `INCOME` : `amount > 0`.
   * `EXPENSE_FIXED` & `EXPENSE_VARIABLE` : `amount < 0`.
   * `OPENING_BALANCE` : n'importe quelle valeur `Decimal` (`< 0`, `== 0`, `> 0`) ; au maximum un `OPENING_BALANCE` non annulé par compte.
   * `INTERNAL_TRANSFER` : `amount != 0` ; créé exclusivement via `create_internal_transfer(source_account, destination_account, amount, date, label, ...)`, qui refuse un montant saisi nul ou négatif et deux comptes identiques, puis insère `-amount` sur `source_account` et `+amount` sur `destination_account` avec le même `transfer_group_id` (section 4.7).
   * `REVERSAL` : `reversed_transaction` obligatoire, même `account`, même `period`, `amount == -reversed_transaction.amount` ; `reversed_transaction` interdit sur tout autre type.
   * Les règles qui ne portent que sur la ligne (signes par type, présence de `reversed_transaction`) sont des contraintes `CHECK` en base, avec leur message en français (évaluées aussi par `full_clean()`) ; celles qui comparent la contre-passation à la transaction annulée sont dans `clean()`. `period` vide est déduite de `date` dans `clean()` ; son format est validé (`validate_period`).
4. **Unicité du pointage des charges fixes** :
   * Impossible de pointer deux fois la même `RecurringExpense` sur la même `period` tant que la transaction existante n'a pas été annulée par un `REVERSAL`.

### 3.6 `Document` (déplacé)
Le modèle `Document` n'appartient plus à `budget` : c'est l'app agnostique `documents` (`DocumentTag`, `Document`), spécifiée dans `docs/ARCHITECTURE_MASTER.md` section 5. Il n'a plus de `document_type`, de `is_bank_dossier` ni de clés `transaction` / `account` / `member` : le classement passe par des étiquettes libres, et les liens par les champs `documents` de `HouseholdMember`, `BankAccount` et `Transaction` (voir journal).

---

## 4. Règles Métier et Services (`budget/services/`)

### 4.1 Calcul des Soldes (`balances.py`)
* **Solde actuel d'un compte** :
  $$\text{current\_balance}(a) = \sum_{t \in \text{Transaction}(account=a)} t.\text{amount}$$
  *(Inclut automatiquement `OPENING_BALANCE`, `INCOME`, `EXPENSE_*`, `INTERNAL_TRANSFER` et `REVERSAL`.)*
* **Solde progressif par ligne (affichage historique)** :
  `with_running_balance(queryset=None)` annote chaque ligne d'un `running_balance` : le solde de son compte après elle, les lignes d'un compte étant ordonnées par `date` puis `id` (une opération antidatée saisie après coup se place à sa date). Calculé par une **sous-requête corrélée** (`Subquery` / `OuterRef`) qui somme, sur tout le compte, les lignes antérieures ou égales (`date < d` ou `date = d` et `id <= i`), et non par une window function : le `WHERE` SQL s'applique avant les fenêtres, si bien qu'une liste filtrée (période, type, catégorie) perdrait les lignes antérieures. Les filtres ajoutés au `QuerySet` renvoyé (ceux de l'admin) ne changent donc jamais les chiffres.

### 4.2 Charges Fixes du Mois & Pointage (`recurring.py`)
Pour une `period` (`YYYY-MM`, par défaut le mois calendaire courant) :
* Une `RecurringExpense` est **active sur la période** si `is_active=True` et que la période est comprise entre le mois de `start_date` et celui de `end_date` (si renseignés) : une charge qui commence le 15 est due pour tout ce mois. Une période mal formée est refusée (`ValidationError`), jamais traitée comme « aucun paiement ».
* Elle est considérée **payée sur la période** s'il existe une `Transaction` avec `transaction_type=EXPENSE_FIXED`, `recurring_expense=re`, `period=period` et `reversal__isnull=True`.
* **Action « Marquer comme payé » (`pay_recurring_expense(re, period=None, amount=None, date=None, notes="")`)** : crée la `Transaction(EXPENSE_FIXED)` avec `amount = -(amount ou re.amount)` (montant de remplacement saisi strictement positif, refusé sinon, jamais converti par `abs()`), `date` = date du jour (ou date choisie), `period` = période donnée ou, à défaut, mois de `date`, `label = re.label`, `account = re.account`, `category = re.category`, `members = re.members`, `recurring_expense = re`, par le helper `_insert` de `transactions.py`. Refusée si la charge n'est pas active sur la période ou y est déjà payée (section 3.5, contrainte 4) ; ces deux contrôles interrogent la base dans le `transaction.atomic()` (verrou `IMMEDIATE`), et non par une contrainte `UNIQUE`, qui interdirait de pointer de nouveau après contre-passation.

### 4.3 Revenus et Prorata (`prorata.py`)
Les calculs analytiques excluent les transactions annulées (`reversal__isnull=True`) ainsi que les types `OPENING_BALANCE`, `INTERNAL_TRANSFER` et `REVERSAL`.
* Pour une `period` donnée :
  * `total_income` = somme des `amount` des `INCOME` actifs sur `period`.
  * **Si `total_income > 0`** (même si une seule personne a perçu un revenu) :
    * Pour chaque `HouseholdMember` actif $m$ :
      $$\text{income}_m = \sum_{t \in \text{INCOME},\; m \in t.\text{members}} \frac{t.\text{amount}}{|t.\text{members}|}$$
    * $\text{prorata}_m = \frac{\text{income}_m}{\text{total\_income}}$ (ex. `100 %` / `0 %` si un seul membre a des revenus).
  * **Si `total_income == 0`** (aucun revenu encore saisi sur la période) :
    * Repli automatique sur le prorata de la **dernière `period` antérieure** ayant `total_income > 0` (avec indication visuelle sur le dashboard : ex. *« Prorata basé sur 2026-11 »*).
    * Si aucune période antérieure n'a de revenu dans toute la base : partage égalitaire $1 / N_{\text{membres}}$.
* **Précisions d'implémentation** (`member_incomes(period)`, `household_prorata(period)` → `HouseholdProrata` immuable : `period`, `source_period` — `None` en partage égal —, `weights`, `is_fallback`, `is_equal_split`, `percentages`, `split(amount)` ; période `None` = mois courant, mal formée → `ValidationError`) :
  * Dans la formule, $t.\text{members}$ ne compte que les **membres actifs** du revenu ; un revenu **sans aucun membre actif** (aucun saisi, ou seulement des membres partis) est partagé à parts égales entre **tous les membres actifs** du foyer. Chaque revenu compté est ainsi entièrement réparti : $\sum_m \text{prorata}_m = 1$, et « `total_income > 0` » équivaut à « au moins un `INCOME` non annulé sur la période ».
  * Seules les périodes **antérieures** servent au repli, jamais une période postérieure.
  * **Arrondis** (`allocate(amount, weights)`) : un montant est toujours réparti à partir des revenus (poids), jamais d'un ratio arrondi ; chaque part est arrondie au centime en `ROUND_HALF_UP`, et l'écart d'arrondi (un ou deux centimes) va au membre de **plus gros poids**, le premier par `pk` en cas d'égalité (ex. `100.01` à 50/50 → `50.00` + `50.01`). La somme des parts égale toujours le total au centime près ; les pourcentages affichés (`percentages`) suivent la même règle et totalisent `100.00`. Le partage d'un revenu entre ses membres utilise la même règle.

### 4.4 Répartition des Dépenses & Reste à Vivre (`analytics.py`)
Pour une `period` donnée :
* **Dépenses fixes (payées + restant à payer sur la période)** :
  * 1 seul membre → 100 % pour ce membre.
  * Plusieurs membres → réparti au **prorata** de la période.
* **Dépenses variables (`EXPENSE_VARIABLE`)** :
  * 1 seul membre → 100 % pour ce membre.
  * Plusieurs membres → **partage égal (50/50)**.
* **Reste à vivre par membre** : `income_m - fixed_share_m - variable_share_m`.
* **Précisions d'implémentation** (`household_breakdown(period)` → `HouseholdBreakdown` immuable : `period`, `prorata`, `income_total`, `fixed_paid`, `fixed_remaining`, `fixed_total`, `variable_total` en montants positifs, et une `MemberBreakdown` par membre actif : `income`, `prorata` en %, `fixed_share`, `variable_share`, `remaining_to_live` ; `fixed_share(amount, members, prorata)` et `variable_share(amount, members, household)` réutilisables ; période `None` = mois courant, mal formée → `ValidationError`) :
  * Une dépense concerne ses **membres actifs**, ou **tout le foyer actif** si elle n'en a aucun (même règle que les revenus en 4.3, `concerned_members`).
  * Une charge fixe à plusieurs membres est répartie au prorata **restreint à ces membres** ; si aucun d'eux n'a de revenu, à parts égales entre eux.
  * `fixed_paid` compte **toutes** les `EXPENSE_FIXED` non annulées de la période, avec ou sans charge liée (argent réellement dépensé) ; `fixed_remaining` = montants usuels des charges dues non payées (section 4.2). L'alerte de la section 4.5 ignore, elle, les `EXPENSE_FIXED` sans charge.
  * `income_m` est toujours le revenu de la période elle-même, même quand le prorata vient d'une période antérieure (repli) : le reste à vivre peut être négatif tant que les revenus du mois ne sont pas saisis.
  * Chaque dépense est répartie séparément par `allocate` (section 4.3) : les parts des membres totalisent exactement les totaux.

### 4.5 Alerte d'Approvisionnement par Compte (`balances.py`)
Pour chaque `BankAccount` actif et une `period` donnée (`account_provisioning(account, period=None)`, `provisioning_by_account(period=None)` : objet `AccountProvisioning` immuable ; période `None` = mois courant, mal formée → `ValidationError`) :
* `current_balance` : solde réel actuel calculé via `SUM(amount)`, quelle que soit la période demandée (pour une période passée, le solde d'aujourd'hui est comparé aux charges de ce mois restées non pointées).
* `fixed_total` : `fixed_paid + fixed_remaining` (montants réellement payés, éventuellement de remplacement, + montants usuels des charges restant à payer).
* `fixed_paid` : somme (en valeur absolue) des paiements de charges de `fixed_payments(period)` (section 4.2 : `EXPENSE_FIXED` liés à une charge, non annulés) débités de ce compte (`Transaction.account`). Une `EXPENSE_FIXED` saisie sans charge liée n'est pas prévue : elle n'est pas comptée.
* `fixed_remaining` : somme des `amount` des `RecurringExpense` actives sur `period` (section 4.2), prélevées sur ce compte et non encore payées (`is_paid=False`).
* `projected_balance` : `current_balance - fixed_remaining`.
* `shortfall` (**À approvisionner**) : `max(Decimal("0.00"), fixed_remaining - current_balance)`.
* `has_warning` : `True` si `current_balance < fixed_remaining` (`shortfall > 0`).
* `member_fixed_share` : part des charges fixes de ce compte revenant à chaque membre (utile pour savoir combien chacun doit virer sur le Compte Joint), répartie comme en section 4.4 (`analytics.fixed_share`, prorata de la période) : c'est `fixed_total` qui est réparti (paiements de `fixed_payments` à leur montant réel + charges restant à payer à leur montant usuel ; `EXPENSE_FIXED` sans charge ignorées), donc la somme des parts égale `fixed_total` au centime ; un paiement est réparti selon ses propres membres (copiés de la charge au pointage) ; dictionnaire membre → montant listant **tous** les membres actifs, `0.00` compris. Totaux et parts sont lus sur les mêmes lignes ; `provisioning_by_account` calcule le prorata une seule fois pour tous les comptes.

### 4.6 Export du Dossier de Preuve (déplacé)
* `build_documents_zip()` vit dans `documents/services/exports.py` (`docs/ARCHITECTURE_MASTER.md` section 5.2) ; `budget` ne fait que lui passer un `QuerySet` de documents.
* Rattacher un justificatif à une `Transaction` existante passe par un service de `budget/services/transactions.py`, qui écrit dans la table de liaison sans jamais appeler `Transaction.save()` : `attach_documents` pour des documents déjà dans le coffre, `attach_new_document` pour déposer un nouveau document (par `documents.services.create_document`) et le rattacher dans un seul `transaction.atomic()`.

### 4.7 Saisie des Opérations (`transactions.py`)
* **`create_transaction`** (saisie manuelle d'un revenu ou d'une dépense) : seuls `INCOME`, `EXPENSE_FIXED` et `EXPENSE_VARIABLE` sont acceptés ; `OPENING_BALANCE`, `INTERNAL_TRANSFER` et `REVERSAL` ont chacun leur service, dont ce chemin contournerait les règles. Le montant est saisi **strictement positif** (nul ou négatif refusé, jamais converti par `abs()`) et le signe est appliqué selon le type. Pas de `recurring_expense` : le pointage d'une charge fixe passe par `pay_recurring_expense` (section 4.2), qui contrôle le double pointage. La ligne et ses membres sont écrits dans un seul `transaction.atomic()`.
* **`reverse_transaction(tx, date=None, label="")`** : insère pour chaque ligne annulée un `REVERSAL` de montant opposé, sur le même compte et dans la **même période** que l'original, même s'il est daté plus tard (date du jour par défaut) ; libellé `"Annulation : <libellé d'origine>"` par défaut, coupé à 200 caractères. Pour un virement, toutes les jambes du `transfer_group_id` sont annulées dans le même `transaction.atomic()`. Le contrôle « déjà annulée » interroge la base dans ce bloc (pas `hasattr(tx, "reversal")`, dont le cache peut être périmé) et porte sur tout le groupe d'un virement ; le mode `IMMEDIATE` de SQLite sérialise deux annulations simultanées. La contre-passation ne copie ni membres, ni catégorie, ni `transfer_group_id` (ignorée par les calculs ; un `transfer_group_id` la mêlerait aux jambes). Renvoie la liste des contre-passations créées.
* **`create_opening_balance(account, amount, date, label="Solde initial")`** : montant enregistré tel quel (négatif, nul ou positif). Au plus un `OPENING_BALANCE` non annulé (`reversal__isnull=True`) par compte ; pour le changer, on l'annule par `reverse_transaction` puis on en crée un nouveau. Le contrôle est fait dans le service, en base dans le bloc `transaction.atomic()` (verrou `IMMEDIATE`), et non par une contrainte `UNIQUE` : « annulé » dépend d'une autre ligne (le `REVERSAL`), qu'une contrainte ne peut pas lire.
* **`create_internal_transfer(source_account, destination_account, amount, date, label, period="", notes="")`** : montant saisi **strictement positif** (nul ou négatif refusé, au lieu de `-abs(amount)`), comptes source et destination différents (comparés par clé). Les deux jambes (`-amount` sur la source, `+amount` sur la destination) partagent un `transfer_group_id` (`uuid4`), la date, la période, le libellé et les notes, sans membres ; elles sont insérées dans un seul `transaction.atomic()` (deux jambes ou aucune). Renvoie le couple `(débit, crédit)`.

---

## 5. Interface Django Unfold (`/admin/`)

### 5.1 Dashboard Principal (`UNFOLD["DASHBOARD_CALLBACK"]`)
Sélecteur de période (`?period=YYYY-MM`, par défaut le mois en cours) avec 5 blocs lisibles :
* **Période** : une valeur mal formée est ramenée au mois en cours, avec une mention à l'écran (jamais de page d'erreur : le dashboard est la page d'accueil de l'admin).
* **Visibilité** : les blocs Finances ne sont montrés qu'aux utilisateurs qui peuvent ouvrir la liste des transactions (permission `view` ou `change`, même règle que le menu latéral) ; le bouton « Marquer comme payé » exige `budget.add_transaction`.
* **Contexte** : `budget/dashboard.py` (`get_budget_dashboard_context(request)` → `BudgetDashboard` immuable) lit seulement les services ; `config/dashboard.py` l'assemble (`docs/ARCHITECTURE_MASTER.md` section 9).
1. **Bandeau d'alertes (si `has_warning` sur au moins un compte)** : alerte rouge/orange listant clairement chaque compte insuffisamment approvisionné (ex. *« Banque A - Compte Joint : solde actuel 120,00 €, reste à prélever 784,81 € → 664,81 € à approvisionner »*).
2. **Cartes KPI du mois** :
   * Revenus de la période
   * Dépenses fixes de la période *(Déjà payé / Reste à payer)*
   * Dépenses variables de la période
   * Total des liquidités (somme des soldes courants + épargne séparée) : « courant » = comptes actifs `CHECKING` et `JOINT`, « épargne » = comptes actifs `SAVINGS` et `INVESTMENT`
3. **Tableau « État des comptes & Approvisionnement »** :
   * Colonnes : Compte, Type, **Solde actuel**, Reste fixe à prélever, **Solde prévisionnel**, **Statut / À approvisionner** (badge OK vert ou Warning rouge), Part fixe par membre.
4. **Tableau « Charges fixes de la période » (pointage rapide)** :
   * Liste toutes les `RecurringExpense` actives du mois avec leur statut (`Payé` / `À payer`) et un bouton **« Marquer comme payé »** (POST protégé CSRF qui crée directement la `Transaction(EXPENSE_FIXED)`) : page `<id>/pay/` de `RecurringExpenseAdmin` (POST seulement, permission `budget.add_transaction`), `pay_recurring_expense` sur la période affichée, datée du jour, au montant usuel ; refus du service en message d'avertissement ; retour sur le dashboard à la même période.
5. **Tableau « Répartition du foyer »** :
   * Par membre : Revenus, Prorata % *(avec source si repli sur mois précédent)*, Part fixe, Part variable, Reste à vivre.

### 5.2 Vues d'Administration Unfold
* **`TransactionAdmin`** (lecture + ajout uniquement, jamais de modification/suppression) :
  * Affichage de la colonne calculée **Solde après opération** (`with_running_balance`, sous-requête corrélée juste même avec les filtres actifs) et d'une colonne **Justificatifs** affichant les liens vers les `documents.Document` liés + une action **« + Joindre un justificatif »** (dépôt d'un document pré-rempli avec `period = tx.period`, puis rattachement par le service, sans modifier la transaction).
  * Filtres : `period`, `account`, `transaction_type`, `category`, présence d'annulation, présence de justificatif (`documents__isnull`).
  * Action en masse **« Annuler par contre-passation »** (crée le `REVERSAL`, POST protégé CSRF) ; pas de bouton par ligne : les actions par ligne d'Unfold sont des liens GET, qui ne doivent jamais écrire dans le grand livre.
  * Formulaire d'ajout ergonomique : saisie du montant en positif autorisée avec conversion automatique du signe selon le type choisi.
  * **Formulaire dédié « Nouveau virement interne »** accessible depuis le menu Unfold (Compte source, Compte destination, Montant, Date, Libellé, Notes) qui appelle `create_internal_transfer()`. Seuls les comptes actifs sont proposés ; pas de champ période (celle des deux jambes est déduite de la date) ; même compte et montant nul ou négatif refusés sous le champ concerné ; page réservée à la permission d'ajout de transactions.
* **`DocumentAdmin`** : déplacé dans `documents/admin.py` (`docs/ARCHITECTURE_MASTER.md` section 5.3).
* **`RecurringExpenseAdmin`** :
  * CRUD complet + action en masse **« Pointer comme payé pour le mois en cours »**.
* **`BankAccountAdmin`** :
  * Affiche en liste le **solde actuel** calculé et le statut d'approvisionnement.
  * Option pratique à la création d'un compte : champ optionnel `initial_balance` / `initial_balance_date` dans le formulaire admin qui génère automatiquement la transaction `OPENING_BALANCE` correspondante (par `create_opening_balance`). Ces champs restent proposés **en modification tant que le compte n'a pas de solde initial non annulé** (compte créé sans solde initial, ou solde initial annulé par contre-passation) ; `TransactionAdmin` ne saisit jamais d'`OPENING_BALANCE`.
  * `autocomplete_fields = ["documents"]`.
* **`HouseholdMemberAdmin`** (avec `autocomplete_fields = ["documents"]` ; `user` choisi à la création puis en lecture seule), **`ExpenseCategoryAdmin`**, **`IncomeTypeAdmin`**.

---

## 6. Tests Automatisés (Données Fictives Uniquement)

Couvrir dans `budget/tests/` :
1. **Immutabilité** : vérifier que `save()` (update), `delete()`, `QuerySet.update()` et `QuerySet.delete()` échouent systématiquement sur `Transaction`.
2. **Soldes & `OPENING_BALANCE`** : compte démarrant à `0.00`, positif et négatif ; calcul du solde courant et du solde progressif, juste même avec une opération antidatée et sur une liste filtrée par période.
3. **Virements internes** : vérification de la création atomique des deux jambes `-X` / `+X`, impact exact sur les deux comptes, impact nul sur les revenus/dépenses du mois, et contre-passation simultanée des deux jambes.
4. **Charges fixes & alertes d'approvisionnement** : pointage d'une charge fixe, rejet d'un double pointage, réactivation après contre-passation, calcul exact de `shortfall` et déclenchement de `has_warning` lorsque `current_balance < fixed_remaining`.
5. **Prorata** : cas 2 revenus + revenu partagé, cas 1 seul membre avec revenu (`100 % / 0 %`), et cas `0 €` de revenu sur le mois courant avec repli sur le dernier mois connu.
6. **Liaison `documents.Document`** : rattachement a posteriori d'un document à une `Transaction` sans casser l'immutabilité (ligne inchangée, lien conservé). Les tests propres au coffre (chemins, extensions, ZIP) sont dans `documents/tests/` (`docs/ARCHITECTURE_MASTER.md` section 5.4).

---

## 7. Hors-Périmètre V1 (Réservé à V2+)

* Vue mobile PWA dédiée.
* Import bancaire CSV/OFX ou Open Banking.
* Suivi de valorisation d'actifs / d'un compte-titres (géré comme compte d'investissement alimenté par virements en V1).
* Graphiques analytiques multi-mois et notifications push (Gotify).
* OCR automatique sur les tickets/factures.

---

## 8. Découpage Cible (1 à 2 Soirées)

### Soirée 1 — Socle, Grand Livre Immuable, Documents, Services & Tests
1. Setup Poetry + Django 6 + modèle utilisateur personnalisé + Django Unfold + SQLite WAL + config `.env` (`MEDIA_ROOT`, `MEDIA_URL`).
2. Modèles dans `budget/models.py` (incluant `Transaction` immuable) + app `documents` (`DocumentTag`, `Document`) reliée à `budget` en M2M + migrations.
3. Services dans `budget/services/` (`transactions.py`, `balances.py`, `recurring.py`, `prorata.py`, `analytics.py`) et `documents/services/exports.py`.
4. Suite complète de tests automatisés validant les 6 axes de la section 6.

### Soirée 2 — Interface Unfold, Virement Interne, Dashboard & Docker
1. Configuration `admin.py` avec Unfold : `TransactionAdmin` (solde progressif, contre-passation, liens vers documents), `DocumentAdmin` dans `documents/admin.py` (action export `.zip`), vue admin dédiée aux virements internes, `RecurringExpenseAdmin` (action pointage), `BankAccountAdmin` (création auto de l'`OPENING_BALANCE`).
2. Dashboard Unfold complet (bandeau d'alertes d'approvisionnement, KPI, tableau comptes, pointage rapide des charges fixes, répartition du foyer).
3. `Dockerfile`, `docker-compose.yml` (volumes SQLite + `media/`), WhiteNoise et script `scripts/backup_db.sh` (backup SQLite à chaud + archive `media/`).

---

## 9. Points ouverts et journal des décisions

Toute décision qui précise ou modifie ce cahier des charges est consignée ici (date, décision,
raison), et la section concernée ci-dessus est mise à jour en conséquence. Une section n'est
jamais supprimée ni condensée sans entrée dans ce journal.

### Points ouverts (à trancher, dans l'ordre où le développement les rencontre)

1. ~~Version de Python / Django~~ : tranché le 2026-12-08 (voir le journal).
2. ~~Modèle utilisateur personnalisé~~ : tranché le 2026-12-08 (voir le journal).
3. ~~`Transaction.recurring_expense` en `SET_NULL`~~ : tranché le 2026-12-08 (voir le journal).
4. ~~`Transaction.members` (M2M)~~ : tranché le 2026-12-08 (voir le journal).
5. ~~Solde progressif et filtres~~ : tranché le 2026-12-09 (voir le journal).
6. **Docker ou Podman** : la machine de développement n'a que Podman 6.2.1, dont
   `podman compose` délègue à podman-compose 1.6.0 (vérifié le 2026-12-09) ; à vérifier sur le
   serveur. Les fichiers restent compatibles avec les deux (`docker-compose.yml`).
7. ~~Script de sauvegarde~~ : tranché le 2026-12-09 (voir le journal).
8. ~~`Transaction.documents` : table de liaison automatique ou explicite~~ : tranché le
   2026-12-08 (voir le journal).
9. ~~Solde initial après la création du compte~~ : tranché le 2026-12-09 (voir le journal).

### Journal

| Date | Décision | Raison |
|---|---|---|
| 2026-12-08 | Spec importée dans `docs/SPEC.md` ; estimations de durée conservées ici, absentes de `ROADMAP.md` | Point de départ du dépôt |
| 2026-12-08 | **Django 6.x** sur **Python 3.15** (celui de la machine) au lieu de Django 5.x / Python 3.12+ (section 2 et 8 modifiées) | La mention de Django 5.x était une erreur : Django 5.x ne prend pas officiellement en charge Python 3.15 |
| 2026-12-08 | **Modèle utilisateur personnalisé vide** `accounts.User(AbstractUser)` créé dès le départ, avant la première migration (sections 2 et 3 modifiées) | Quasi gratuit au départ, très coûteux à introduire sur une base existante |
| 2026-12-08 | **`HouseholdMember.user` en `PROTECT`** au lieu de `CASCADE` (section 3.1 modifiée, point ouvert n° 4 tranché en partie) | Supprimer un utilisateur ne doit jamais supprimer son profil, ni modifier les transactions qui le référencent ; un membre qui part est désactivé (`is_active=False`) |
| 2026-12-08 | Règles de `RecurringExpense` doublées par des **contraintes `CHECK`** en base (section 3.4 complétée) | `objects.create()` n'appelle pas `full_clean()` : sans contrainte, une charge invalide pourrait entrer en base hors de l'admin |
| 2026-12-08 | **`Transaction.recurring_expense` en `PROTECT`** au lieu de `SET_NULL` (section 3.5 modifiée, point ouvert n° 3 tranché ; texte du point condensé en un renvoi au journal) | `SET_NULL` est appliqué par un `UPDATE` SQL direct qui contourne le `TransactionQuerySet` et ferait perdre leur charge aux pointages passés ; une charge pointée se retire par `is_active=False` ou `end_date` |
| 2026-12-08 | **Table de liaison explicite `TransactionMember`** pour `Transaction.members` : clés en `PROTECT`, lignes jamais modifiées ni supprimées, membres écrits une seule fois à la création (sections 3, 3.1 et 3.5 modifiées : 8 tables ; point ouvert n° 4 tranché ; texte du point condensé en un renvoi au journal) | Avec la table automatique, supprimer un `HouseholdMember` efface ses liens sans signal `m2m_changed` ; une table explicite règle la suppression (`PROTECT`) et les modifications (QuerySet gardé) avec les mêmes outils que `Transaction`. Contrepartie : `members` ne peut pas figurer dans `fields` d'un `ModelAdmin` (`admin.E013`), le formulaire d'ajout de `TransactionAdmin` utilisera un champ de formulaire |
| 2026-12-08 | Immutabilité de `Transaction` précisée (section 3.5, contraintes 1 et 3) : `full_clean()` et `INSERT` forcé dans `save()`, `bulk_create()` bloqué, QuerySet gardé aussi comme manager de base, règles de signe en contraintes `CHECK` | Aucune écriture non validée ni aucun contournement du grand livre, par aucun chemin ; une même règle `CHECK` protège la base et donne le message français de `full_clean()` |
| 2026-12-08 | **Architecture modulaire** (`docs/ARCHITECTURE_MASTER.md`) : `Document` sort de `budget` pour l'app agnostique `documents` ; section 3.6 **condensée** en un renvoi (champs `document_type`, `is_bank_dossier`, `transaction`, `account`, `member` et chemins `tx_` / `free_` supprimés) ; `budget` passe à 7 tables ; champs `documents` (M2M) ajoutés en 3.1, 3.3 et 3.5 ; principe 5, sections 2, 4.6, 5.2, 6 (axe 6) et 8 modifiées ; point ouvert n° 8 ajouté | Un seul coffre partagé par toutes les apps de la suite, qui ne connaît aucune app métier : la liaison est portée par les consommateurs, le classement par des étiquettes libres |
| 2026-12-08 | **Table de liaison explicite `TransactionDocument`** pour `Transaction.documents` : clés en `PROTECT`, liens ajoutables à tout moment mais jamais modifiés ni supprimés (sections 3 et 3.5 modifiées : 8 tables ; point ouvert n° 8 tranché, texte condensé en un renvoi au journal). Les liens `documents` de `HouseholdMember` et `BankAccount` restent des tables automatiques | Avec la table automatique, supprimer un `Document` efface ses liens en SQL direct et `remove()` détache un justificatif sans trace. Contrepartie acceptée : un document rattaché ne peut plus être supprimé du coffre, un rattachement erroné reste visible |
| 2026-12-09 | **`create_transaction`** (section 4.7 ajoutée) : types limités à `INCOME` / `EXPENSE_FIXED` / `EXPENSE_VARIABLE` (`OPENING_BALANCE` refusé en plus de `INTERNAL_TRANSFER` et `REVERSAL`), montant saisi strictement positif sans conversion, pas de `recurring_expense` | Chaque type spécial a un service qui porte sa règle (un seul solde initial par compte, deux jambes, contre-passation exacte, pas de double pointage) ; un signe négatif saisi est une erreur à signaler, pas à corriger en silence |
| 2026-12-09 | **`reverse_transaction`** (section 4.7 complétée) : période de l'original, date du jour par défaut, libellé préfixé « Annulation : », contrôle « déjà annulée » en base sur tout le groupe d'un virement au lieu de `hasattr(tx, "reversal")` (section 3.5, contrainte 2), membres / catégorie / `transfer_group_id` non copiés | `hasattr` lit un cache d'instance qui peut être périmé (autre onglet, autre jambe du virement) ; la période d'origine corrige les chiffres du mois concerné ; un `transfer_group_id` copié mêlerait les contre-passations aux jambes |
| 2026-12-09 | **`create_opening_balance`** (section 4.7 complétée) : unicité du solde initial non annulé contrôlée dans le service, sous verrou `IMMEDIATE`, recréation permise après contre-passation | Une contrainte `UNIQUE` conditionnelle interdirait de recréer le solde après annulation, car l'état « annulé » est porté par une autre ligne |
| 2026-12-09 | **`create_internal_transfer`** (sections 3.5 contrainte 3 et 4.7 modifiées) : montant saisi strictement positif, refusé sinon, au lieu de `-abs(amount)` ; comptes distincts ; jambes sans membres | Cohérent avec `create_transaction` : un signe négatif saisi est signalé, pas corrigé en silence ; les calculs ignorent les virements |
| 2026-12-09 | **Solde progressif par sous-requête corrélée** (`with_running_balance`, `Subquery` / `OuterRef`) au lieu de la window function (sections 4.1, 5.2 et 6 axe 2 modifiées ; point ouvert n° 5 tranché, texte condensé en un renvoi au journal) | Le `WHERE` SQL s'applique avant les fenêtres : avec une window function, la colonne « Solde après opération » de l'admin serait fausse dès qu'un filtre (période, type) écarte des lignes antérieures. Coût accepté : une sous-requête par ligne affichée, négligeable à l'échelle d'un foyer avec la pagination (index composé `(account, date, id)` possible plus tard) |
| 2026-12-09 | **Charge active sur la période** comparée au mois (section 4.2 précisée) : l'intervalle `[start_date, end_date]` chevauche le mois de la période ; « payée » lue dans le grand livre (`fixed_payments`), jamais stockée sur la charge | Une période est un mois : une charge qui commence ou finit en cours de mois est due ce mois-là ; un état « payée » stocké devrait être remis à zéro chaque mois et après chaque contre-passation |
| 2026-12-09 | **`pay_recurring_expense`** (section 4.2 modifiée) : montant de remplacement strictement positif au lieu de `-abs(...)` ; pointage refusé hors période active ; période par défaut = mois de la date ; double pointage contrôlé en base sous verrou `IMMEDIATE` | Cohérent avec `create_transaction` (signe saisi signalé, pas corrigé) ; une charge désactivée ou terminée n'apparaît dans aucune liste et ne doit pas être pointée par erreur ; une contrainte `UNIQUE` ne peut pas lire l'état « annulé » porté par le `REVERSAL` |
| 2026-12-09 | **Alerte d'approvisionnement** (section 4.5 précisée) : `fixed_total` = `fixed_paid + fixed_remaining` ; `fixed_paid` lu par `fixed_payments` sur le compte débité, sans les `EXPENSE_FIXED` hors charge ; `current_balance` = solde actuel quelle que soit la période ; `member_fixed_share` reporté à l'étape du prorata (ROADMAP section 9) | Le total reflète les montants réellement payés (facture variable) ; une seule définition de « payée » dans le projet ; l'alerte est en temps réel (principe 4) ; la part par membre dépend du prorata de la section 4.3, pas encore écrit |
| 2026-12-09 | **Prorata** (section 4.3 précisée) : un revenu compte pour ses seuls membres actifs ; sans membre actif, pour tous les membres actifs du foyer ; montants répartis par `allocate` (parts arrondies en `ROUND_HALF_UP`, écart d'arrondi au plus gros poids, premier par `pk` en cas d'égalité) ; repli sur les seules périodes antérieures | La formule d'origine laissait sans destinataire un revenu sans membre ou la part d'un membre inactif : les parts n'auraient plus totalisé 100 %. Un ratio arrondi puis multiplié perd ou crée des centimes ; donner l'écart au plus gros poids évite qu'un membre à 0 % reçoive -0,01 € |
| 2026-12-09 | **Répartition** (section 4.4 précisée) : dépense sans membre actif → tout le foyer actif ; charge fixe au prorata restreint à ses membres (parts égales si aucun revenu parmi eux) ; `fixed_paid` de la répartition inclut les `EXPENSE_FIXED` sans charge liée ; reste à vivre calculé sur les revenus de la période même en cas de repli ; règle « membres concernés » commune aux revenus et dépenses (`concerned_members`) | Une seule règle pour toutes les lignes évite des parts qui ne totalisent pas la dépense ; une dépense fixe hors catalogue est de l'argent dépensé et doit peser sur le reste à vivre, alors que l'alerte ne regarde que les prélèvements prévus ; le reste à vivre décrit le mois réel, le repli ne sert qu'à répartir les charges |
| 2026-12-09 | **`member_fixed_share`** (section 4.5 précisée) : répartit `fixed_total` du compte (définition de l'alerte, sans les `EXPENSE_FIXED` hors charge) par `analytics.fixed_share` ; paiement réparti selon ses propres membres ; tous les membres actifs listés, `0.00` compris ; `fixed_paid` / `fixed_remaining` additionnés en Python sur les lignes lues pour la répartition au lieu d'un `Sum` SQL | La part de chacun doit totaliser exactement ce que le compte doit couvrir dans le mois ; une seule règle de partage des charges fixes (section 4.4) ; lire une seule fois les lignes rend totaux et parts cohérents même si un pointage arrive entre deux requêtes ; colonnes du dashboard stables |
| 2026-12-09 | **`HouseholdMemberAdmin` : `user` en lecture seule après la création** (section 5.2 complétée) | `HouseholdMember` n'a pas de nom propre : changer son utilisateur ferait passer revenus, transactions et historique de prorata au nom d'une autre personne, sans trace dans le grand livre |
| 2026-12-09 | Point ouvert n° 9 ajouté (saisie d'un solde initial après la création du compte) | Constaté en écrivant `BankAccountAdmin` : la spec ne prévoit le solde initial qu'à la création, ce qui laisse sans écran un compte sans solde initial actif |
| 2026-12-09 | **Solde initial saisi depuis `BankAccountAdmin`** (option A ; section 5.2 modifiée ; point ouvert n° 9 tranché, texte condensé en un renvoi au journal) : les champs « Solde initial » restent proposés en modification tant que le compte n'a pas de solde initial non annulé ; `TransactionAdmin` garde ses trois types de saisie (`INCOME`, `EXPENSE_FIXED`, `EXPENSE_VARIABLE`). Texte condensé du point : « `BankAccountAdmin` ne propose les champs « Solde initial » qu'à la création et `TransactionAdmin` refuse `OPENING_BALANCE` : un compte créé sans solde initial, ou dont le solde initial a été annulé, n'a aucun écran pour en saisir un » | Le solde initial reste rattaché à son compte ; le formulaire de `TransactionAdmin` n'a pas à devenir conditionnel (montant signé pour un seul type, catégorie et membres sans objet) |
| 2026-12-09 | **Contre-passation dans `TransactionAdmin` par action en masse seulement** (section 5.2 modifiée : « Action en masse / bouton ligne » devient « Action en masse », le bouton par ligne est abandonné) ; les deux jambes d'un virement cochées ensemble ne sont annulées qu'une fois | Les actions par ligne d'Unfold 0.112 (`actions_row`) sont des liens GET : une écriture dans le grand livre déclenchée par un GET échappe à la protection CSRF et peut partir d'un préchargement ou d'une page tierce |
| 2026-12-09 | **Service `attach_new_document`** (section 4.6 complétée) : dépôt par `documents.services.create_document` puis `attach_documents` dans un seul `transaction.atomic()`, appelé par la page « + Joindre un justificatif » de `TransactionAdmin` | Deux écritures sur deux apps : elles relèvent des services (`CLAUDE.md`) et ne doivent jamais laisser un document du coffre sans son rattachement |
| 2026-12-09 | **Page « Nouveau virement interne »** (section 5.2 précisée) : comptes actifs seulement, pas de champ période, erreurs « même compte » et « montant non positif » affichées sous leur champ, permission `budget.add_transaction` exigée | Un compte clos ne reçoit plus de mouvement ; un virement est ignoré par tous les calculs de la période, la date suffit à la classer ; la spec 5.2 ne listait pas de période |
| 2026-12-09 | **Dashboard, contexte** (section 5.1 précisée) : période mal formée ramenée au mois courant avec mention ; liquidités « courant » = `CHECKING` + `JOINT`, « épargne » = `SAVINGS` + `INVESTMENT`, comptes actifs seulement ; blocs Finances réservés à la permission de voir les transactions, bouton de pointage à `budget.add_transaction` ; contexte construit par `budget/dashboard.py` | La page d'accueil doit toujours s'ouvrir ; un placement reste de l'épargne, non disponible au quotidien ; un compte clos n'a plus de solde ; mêmes règles d'accès que le menu latéral et l'action de pointage de `RecurringExpenseAdmin` |
| 2026-12-09 | **Bouton « Marquer comme payé »** (section 5.1, bloc 4 précisé) : page POST `<id>/pay/` de `RecurringExpenseAdmin`, période affichée envoyée par un champ caché, paiement daté du jour au montant usuel, redirection vers le dashboard sur la même période | Une seule règle de permission (`has_pay_permission`) pour l'action en masse et le bouton ; POST puis redirection : un rechargement de la page ne renvoie rien, et un GET (lien, préchargement) n'écrit jamais dans le grand livre |
| 2026-12-09 | **Statiques de production** (section 2 précisée) : WhiteNoise avec `CompressedStaticFilesStorage` (gzip, sans manifeste) au lieu de `CompressedManifestStaticFilesStorage` ; Gunicorn configuré par `gunicorn.conf.py` à la racine, écoute sur `127.0.0.1:8000` par défaut, adresse et nombre de workers (2) surchargés par `GUNICORN_BIND` / `GUNICORN_WORKERS` | Avec le manifeste strict, `{% static %}` lève une erreur tant que `collectstatic` n'a pas tourné : toute la suite de tests (gabarits de l'admin rendus avec `DEBUG=False`) casserait sans réglage propre aux tests ; le cache long des noms hachés n'apporte rien à deux utilisateurs. Une exécution locale ne doit jamais être joignable depuis le réseau par erreur ; le conteneur choisira son adresse |
| 2026-12-09 | **Image Docker** (section 2 précisée) : base `python:3.15-slim-trixie` (série figée, correctif libre), construction en deux temps (Poetry 2.4.3 hors de l'image finale), utilisateur non root `folio` (UID 1000), **`collectstatic` à la construction** au lieu du démarrage prévu par `ROADMAP.md` (avec une `SECRET_KEY` factice limitée à cette commande), `migrate` au démarrage, données dans `/data/db/` et `/data/media` | Les statiques ne changent qu'avec le code : les calculer une fois accélère le démarrage et évite de donner à l'utilisateur non root un droit d'écriture sur `staticfiles/` ; la base, elle, vit dans un volume et ne peut être migrée qu'au démarrage ; le mode WAL crée des fichiers à côté de la base, d'où un dossier monté plutôt qu'un fichier |
| 2026-12-09 | **`docker-compose.yml`** (section 2 précisée, point ouvert n° 6 complété) : projet nommé `folio`, **volumes nommés** `db` et `media` plutôt que des dossiers de l'hôte, `.env` passé par `env_file`, port publié sur **`127.0.0.1`** par défaut et exposé au tailnet par `tailscale serve` (HTTPS), IP Tailscale possible par `FOLIO_HOST` ; `restart: unless-stopped` | Sous Podman rootless, un dossier de l'hôte apparaît comme appartenant à `root` dans le conteneur (UID décalés) et demande une étiquette SELinux, alors qu'un volume neuf reprend le propriétaire `folio` de l'image ; un nom de projet fixe garde les mêmes volumes quel que soit le dossier du dépôt ; l'écoute locale n'expose jamais le service au réseau local, donne du HTTPS et ne dépend pas de `tailscaled` au démarrage |
| 2026-12-09 | **`scripts/backup_db.sh`** (section 2 modifiée : « API backup SQLite (`sqlite3 ... ".backup ..."`) » remplacé par la méthode retenue ; point ouvert n° 7 tranché, texte condensé en un renvoi au journal) : script `sh` lancé sur l'hôte ; base copiée dans le conteneur en marche par `sqlite3.Connection.backup()` vers une base en mémoire, ouverte en lecture seule (`mode=ro`), vérifiée par `integrity_check`, envoyée par `serialize()` sur la sortie standard de `compose exec -T` ; puis `media/` en `tar` non compressé ; résultat dans `backups/<date>_<heure>/` (`BACKUP_DIR`, `COMPOSE` surchargeables), dossier `.partial` renommé à la fin, droits `umask 077` ; service arrêté → refus. Texte condensé du point : « le CLI `sqlite3` est absent de la machine et des images Python *slim* ; l'API `sqlite3.Connection.backup()` de Python fait la même sauvegarde à chaud sans dépendance » | Sous Podman rootless, l'utilisateur `folio` du conteneur ne peut pas écrire dans un dossier de l'hôte (UID décalés) et un conteneur lancé en `root` risquerait de laisser des `-wal` / `-shm` inaccessibles à l'application : passer par la sortie standard évite toute écriture dans le conteneur ou les volumes et marche aussi avec `docker compose` ; `podman volume export` ne fait qu'une copie brute, non cohérente pendant une écriture ; l'image n'a pas `gzip`, et PDF et photos sont déjà compressés ; la base est copiée avant les médias pour qu'une ligne `Document` n'existe jamais sans son fichier |
| 2026-12-09 | **`scripts/restore_backup.sh`** (section 2 complétée) : restauration par un script plutôt que par une procédure manuelle ; `compose run` avec `--entrypoint sh`, fichiers reçus sur l'entrée standard ; **volumes non vides refusés**, sans option pour forcer ; médias d'abord, base ensuite, écrite en `.partial`, contrôlée (`integrity_check` et présence de `django_migrations`) puis renommée | Écrits par `folio` dans le conteneur, les fichiers ont le bon propriétaire sous Podman rootless ; sans l'`entrypoint`, `migrate` ne crée pas de base vide avant la restauration ; des volumes vides excluent une application en marche, un ancien `-wal` rejoué sur la base restaurée et toute perte de données par erreur ; `integrity_check` seul accepte une base SQLite étrangère ou vide |
| 2026-12-13 | **Exemples généralisés avant le passage en public du dépôt** (sections 1, 3.3, 5 et 7, sans changement de règle) : les noms d'établissements et de produits bancaires réels donnés en exemple remplacés par des noms génériques (« Banque A », « livrets d'épargne », « compte-titres ») ; montants de l'exemple du bandeau d'alertes conservés (fictifs, repris par les tests). | Aucune donnée personnelle dans un dépôt public (décision de l'auteur). |
