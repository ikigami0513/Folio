# ROADMAP — Folio V1

Folio est une suite en monolithe modulaire (`accounts` → `documents` → `budget`, puis
`inventory` et `projects` après la V1). Références : `docs/ARCHITECTURE_MASTER.md` (suite,
app `documents`) et `docs/SPEC.md` (app `budget`). Chaque point est vérifiable ; une étape
n'est cochée que lorsque la suite de tests est verte. Hors-périmètre : `docs/SPEC.md`
section 7.

## Soirée 1 — Socle, grand livre, services et tests

### 1. Socle du projet

- [x] Décision prise sur la version Python / Django (point ouvert n° 1) et consignée dans `docs/SPEC.md`
- [x] Décision prise sur le modèle utilisateur personnalisé (point ouvert n° 2) et consignée dans `docs/SPEC.md`
- [x] `git init` ; `.gitignore` couvre `.venv/`, `.env`, la base SQLite (`*.sqlite3*`), `media/`, `staticfiles/`, `__pycache__/` ; `git check-ignore .env` le confirme
- [x] Poetry configuré (`virtualenvs.in-project = true`, `package-mode = false`) ; Django, django-unfold, django-environ, whitenoise et gunicorn installés ; versions notées dans `CLAUDE.md`
- [x] Projet Django créé (package `config/`, apps `accounts/` et `budget/`) ; `poetry run python manage.py check` ne signale rien
- [x] `accounts.User(AbstractUser)` vide et `AUTH_USER_MODEL = "accounts.User"` en place **avant la toute première migration** ; `createsuperuser` crée un `accounts.User`
- [x] Réglages lus depuis `.env` (`SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, chemin de la base, `MEDIA_ROOT`, `MEDIA_URL`) ; `.env.example` versionné sans secret
- [x] Langue `fr`, fuseau `Europe/Paris`, `USE_TZ = True`
- [x] SQLite ouvert en WAL avec `foreign_keys` activé : `PRAGMA journal_mode` renvoie `wal` sur la base créée par `migrate`
- [x] Unfold placé avant `django.contrib.admin` ; après `createsuperuser`, `/admin/` s'affiche avec le thème Unfold
- [x] La suite de tests se lance et passe (3 tests)

### 2. Modèles de référence

- [x] `HouseholdMember` (`user` en `OneToOneField`, `is_active`) ; `__str__` renvoie le prénom ou, à défaut, l'identifiant
- [x] `ExpenseCategory` et `IncomeType` (`name` unique, `is_active`)
- [x] `BankAccount` (`account_type` parmi `CHECKING` / `JOINT` / `SAVINGS` / `INVESTMENT`, `owners`, `is_active`), sans aucun champ de solde ; `__str__` = `"<banque> - <nom>"`
- [x] `RecurringExpense` : `amount` strictement positif, `day_of_month` entre 1 et 31, `start_date ≤ end_date` refusé sinon (message en français)
- [x] Tous les `verbose_name` et libellés de choix en français
- [x] Tests : `__str__` et validations de ces modèles

### 3. Grand livre `Transaction`

- [x] Modèle `Transaction` avec tous les champs de la spec 3.5, `period` et `transfer_group_id` indexés
- [x] Décision prise sur `recurring_expense` `SET_NULL` → `PROTECT` (point ouvert n° 3)
- [x] `period` remplie depuis `date` si vide ; format `YYYY-MM` validé
- [x] Validation des signes par type (`INCOME > 0`, `EXPENSE_* < 0`, `INTERNAL_TRANSFER ≠ 0`, `REVERSAL` = opposé exact, même compte, même période que la transaction annulée)
- [x] `save()` sur une transaction existante et `delete()` lèvent `ValidationError`
- [x] `TransactionQuerySet` : `.update()` et `.delete()` en masse lèvent `ValidationError`
- [x] Décision prise et appliquée sur `members` après création et sur la suppression d'un `HouseholdMember` (point ouvert n° 4) : table de liaison `TransactionMember` explicite, écrite une seule fois, clés en `PROTECT`
- [x] Migration initiale créée et appliquée ; `makemigrations --check --dry-run` ne signale rien
- [x] Tests axe 1 (immutabilité) : `save()` en mise à jour, `delete()`, `QuerySet.update()`, `QuerySet.delete()` échouent tous, et la ligne en base est inchangée

### 4. App `documents` et liaison à `budget`

- [x] Validateur de période déplacé dans `common/validators.py` ; `makemigrations --check --dry-run` ne signale rien
- [x] `accounts.User.__str__` renvoie le prénom ou, à défaut, l'identifiant
- [x] App `documents` créée, après `accounts` et avant `budget` dans `INSTALLED_APPS`, sans aucun import de `budget`
- [x] `DocumentTag` (`name` et `slug` uniques) et `Document` (ni type ni clé vers une app métier) ; libellés en français
- [x] `document_upload_path` : `documents/<YYYY>/<MM>/<uuid8><ext>` avec période, `documents/general/<uuid8><ext>` sans
- [x] Extensions limitées à la liste de `docs/ARCHITECTURE_MASTER.md` 5.1 (sans `svg`) ; période validée au format `AAAA-MM`
- [x] Service `create_document` (validation complète, étiquettes)
- [x] Service `build_documents_zip` : `<période ou general>/<nom nettoyé><ext>`, collisions suffixées `_2`, `_3`
- [x] `DocumentAdmin` (recherche, filtres, `uploaded_by` automatique, action « Télécharger l'archive ZIP ») et `DocumentTagAdmin` (slug pré-rempli)
- [x] Champs `documents` sur `HouseholdMember`, `BankAccount` et `Transaction` (table `TransactionDocument` : liens jamais retirés, document rattaché non supprimable)
- [x] Service `attach_documents` : rattachement a posteriori, ligne `Transaction` inchangée
- [x] Migrations créées et appliquées ; `makemigrations --check --dry-run` ne signale rien
- [x] Tests `documents/tests/` (`MEDIA_ROOT` temporaire) : chemins, extension refusée, période invalide, étiquettes, ZIP avec collisions, admin (`uploaded_by`, action ZIP)
- [x] Tests axe 6 : rattachement sans modification de la transaction ; retrait de lien et suppression d'un document rattaché refusés

### 5. Services : transactions (`budget/services/transactions.py`)

- [x] `create_transaction` : saisie d'un montant positif acceptée (nul ou négatif refusé), signe appliqué selon le type ; `OPENING_BALANCE`, `INTERNAL_TRANSFER` et `REVERSAL` refusés par ce chemin
- [x] `create_opening_balance` : montant négatif, nul ou positif ; refus d'un second `OPENING_BALANCE` non annulé sur le même compte
- [x] `create_internal_transfer` : deux jambes `-X` / `+X` atomiques, même `transfer_group_id`, comptes source et destination différents, montant > 0
- [x] `reverse_transaction` : crée le `REVERSAL` ; annule les deux jambes d'un virement dans un seul `transaction.atomic()` ; refuse une transaction déjà annulée ou de type `REVERSAL`
- [x] Tests axe 3 (virements) : deux jambes créées ou aucune, impact exact sur les deux soldes, impact nul sur revenus et dépenses du mois, contre-passation des deux jambes
- [x] Test : `OPENING_BALANCE` annulé puis recréé accepté

### 6. Services : soldes (`budget/services/balances.py`)

- [x] `current_balance(account)` = somme de toutes ses transactions, `Decimal("0.00")` si aucune
- [x] Solde progressif par ligne, ordonné par `date` puis `id`, juste même quand la liste est filtrée (point ouvert n° 5)
- [x] Tests axe 2 : comptes ouverts à `0.00`, en positif et en négatif ; solde progressif juste avec une opération antidatée saisie après coup

### 7. Services : charges fixes (`budget/services/recurring.py`)

- [x] Charge « active sur la période » : `is_active` et période comprise entre les mois de `start_date` et `end_date`
- [x] Charge « payée sur la période » : `EXPENSE_FIXED` liée, même période, non annulée
- [x] `pay_recurring_expense` (montant de remplacement et date optionnels) ; refus d'un double pointage sur la même période
- [x] Tests axe 4 (pointage) : pointage, rejet du double pointage, pointage de nouveau possible après contre-passation, charge hors de ses dates ignorée

### 8. Services : alerte d'approvisionnement (`balances.py`)

- [x] Par compte actif et par période : `current_balance`, `fixed_total`, `fixed_paid`, `fixed_remaining`, `projected_balance`, `shortfall`, `has_warning`
- [x] Tests axe 4 (alertes) : `shortfall` exact, `has_warning` vrai seulement si `current_balance < fixed_remaining`, faux à l'égalité

### 9. Services : prorata et répartition (`prorata.py`, `analytics.py`)

- [x] Prorata de la période : revenus actifs, revenu partagé divisé entre ses membres, transactions annulées et types `OPENING_BALANCE` / `INTERNAL_TRANSFER` / `REVERSAL` exclus
- [x] Repli sur la dernière période antérieure avec revenus (période source renvoyée), puis partage égal si aucune
- [x] Répartition : charges fixes (payées + à payer) au prorata si plusieurs membres, variables à parts égales, 100 % si un seul membre ; reste à vivre par membre
- [x] `member_fixed_share` de l'alerte d'approvisionnement (`balances.py`) : part des charges fixes de chaque compte par membre, au prorata de la période
- [x] Arrondis en `ROUND_HALF_UP` ; la somme des parts égale le total au centime près
- [x] Tests axe 5 : deux revenus + un revenu partagé, un seul membre avec revenu (100 % / 0 %), aucun revenu sur le mois avec repli, aucun revenu dans toute la base
- [x] Tests axe 3 complétés : un virement n'a aucun effet sur le prorata ni sur la répartition de la période

### 10. Fin de la soirée 1

- [x] Suite complète verte (6 axes de la spec section 6 et tests de `documents/`)
- [x] `makemigrations --check --dry-run` ne signale rien

## Soirée 2 — Interface Unfold, dashboard, Docker

### 11. Admin des référentiels

- [x] `HouseholdMemberAdmin` (`autocomplete_fields = ["documents"]`), `ExpenseCategoryAdmin`, `IncomeTypeAdmin`
- [x] `BankAccountAdmin` : `autocomplete_fields = ["documents"]`
- [x] `BankAccountAdmin` : colonnes solde actuel et statut d'approvisionnement du mois
- [x] `BankAccountAdmin` : champs facultatifs « Solde initial » et « Date du solde initial » à la création, qui créent l'`OPENING_BALANCE` via le service
- [x] `RecurringExpenseAdmin` : CRUD et action « Pointer comme payé pour le mois en cours » (charges déjà pointées signalées, pas d'erreur bloquante)
- [x] Tests (client de test) : création d'un compte avec solde initial, action de pointage
- [x] `BankAccountAdmin` : champs « Solde initial » proposés aussi en modification tant que le compte n'a pas de solde initial non annulé (point ouvert n° 9)

### 12. `TransactionAdmin`

- [x] Aucune modification ni suppression possible (droits à `False`, pas de bouton, accès direct refusé)
- [x] Formulaire d'ajout : montant saisi en positif, signe appliqué par le service ; types proposés limités à `INCOME`, `EXPENSE_FIXED`, `EXPENSE_VARIABLE`
- [x] Colonne « Solde après opération » juste même avec un filtre de période actif
- [x] Colonne « Justificatifs » : liens vers les documents liés et action « + Joindre un justificatif » (période pré-remplie, rattachement par le service)
- [x] Filtres : période, compte, type, catégorie, annulée ou non, avec ou sans justificatif
- [x] Action « Annuler par contre-passation » (virement : deux jambes) avec message de succès ou d'erreur en français
- [x] Recherche par libellé
- [x] Tests (client de test) : page de modification refusée, suppression refusée, contre-passation par l'action

### 13. Virement interne

- [x] Vue admin « Nouveau virement interne » (compte source, compte destination, montant, date, libellé, notes) qui appelle `create_internal_transfer`
- [x] Entrée dans le menu latéral Unfold
- [x] Erreurs de validation affichées dans le formulaire (même compte, montant nul)
- [x] Test : un POST valide crée les deux jambes

### 14. Dashboard (`UNFOLD["DASHBOARD_CALLBACK"]`)

- [x] Menu latéral Unfold : Vue d'ensemble, Finances, Coffre documentaire, Administration (`docs/ARCHITECTURE_MASTER.md` section 9)
- [x] Sélecteur de période `?period=YYYY-MM` (mois courant par défaut, valeur invalide ramenée au mois courant)
- [x] Bandeau d'alertes listant chaque compte à approvisionner avec solde actuel, reste à prélever et montant à approvisionner
- [x] Cartes KPI : revenus, dépenses fixes (payé / reste à payer), dépenses variables, total des liquidités (courant et épargne séparés)
- [x] Tableau « État des comptes & Approvisionnement » avec badge OK / à approvisionner et part fixe par membre
- [x] Tableau « Charges fixes de la période » avec statut et bouton « Marquer comme payé » (POST protégé CSRF, retour sur la même période)
- [x] Tableau « Répartition du foyer » : revenus, prorata (avec « Prorata basé sur AAAA-MM » en cas de repli), part fixe, part variable, reste à vivre
- [x] Tests : dashboard en 200 sur base vide et avec données ; le bouton de pointage crée la transaction et refuse le double pointage

### 15. Production, Docker et sauvegarde

- [x] `config/wsgi.py` servi par Gunicorn ; WhiteNoise sert les statiques après `collectstatic`
- [x] Médias servis aux seuls utilisateurs connectés
- [x] `Dockerfile` : utilisateur non root, dépendances installées par Poetry, `collectstatic` à la construction, `migrate` au démarrage
- [x] `docker-compose.yml` : volumes persistants pour la base et `media/`, `.env` lu, port exposé pour Tailscale
- [x] Le conteneur démarre, `/admin/` répond, les données survivent à un `down` puis `up`
- [ ] `scripts/backup_db.sh` : sauvegarde à chaud de la base (point ouvert n° 7) et archive de `media/` dans un dossier horodaté
- [ ] Restauration testée : une sauvegarde rechargée dans un conteneur neuf retrouve soldes et documents

### 16. Recette V1

- [ ] Scénario manuel complet sur base vierge, sans donnée réelle : membres, comptes avec solde initial, charges fixes, revenu, virement, pointage, contre-passation, justificatif rattaché à une transaction, document libre étiqueté, export ZIP, alerte d'approvisionnement visible
- [ ] Suite de tests complète verte
- [ ] Aucune fonctionnalité de la spec section 7 introduite ; aucune commande de seed ; ni `inventory` ni `projects` commencés

## Après la V1 — extensions (pipeline `tasks/queue/`)

- [ ] Tickets `tasks/queue/` de `inventory` rédigés (`docs/ARCHITECTURE_MASTER.md` section 7.4)
- [ ] Tickets `tasks/queue/` de `projects` rédigés (`docs/ARCHITECTURE_MASTER.md` section 8.4)
