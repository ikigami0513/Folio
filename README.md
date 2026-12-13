# Folio

Folio is a **self-hosted suite of household tools** for a two-person home: a bank ledger and
budget, a shared document vault, a multi-location inventory and a project tracker. It runs as a
single Django application behind a private network (for example Tailscale), with one SQLite
database, one media folder and one interface: the [Unfold](https://github.com/unfoldadmin/django-unfold)
theme of the Django admin.

> **Language.** The user interface is in **French** (labels, menus, messages). Code, comments,
> docstrings and tests are in English. The design and working documents in `docs/`, `tasks/`
> and `CLAUDE.md` are in French.

## Features

| App | What it does | Key principle |
|---|---|---|
| `accounts` | Custom user model (`AbstractUser`, no extra field) | Declared before the first migration |
| `documents` | Shared vault of files (receipts, payslips, manuals…) with free tags and `.zip` export | **Agnostic**: no foreign key to any business app; each consumer declares its own `ManyToManyField` to `Document` |
| `budget` | Bank accounts, internal transfers, fixed charges, household pro-rata split, funding alerts, dashboard | **Immutable ledger**: transactions are append-only, corrections go through reversing entries, every balance is computed |
| `inventory` | Several inventories (workshop, cellar…), bin codes such as `A-4-2`, low-stock alerts | Quantities only change through atomic stock movements |
| `projects` | Projects with tasks, session log, decisions, links and supplies taken from the inventory | **Role-based isolation**: each project has owners, editors and viewers; a user only sees the projects they belong to |

The admin dashboard has one tab per app (Finances, Inventory, Projects), each shown only to
users allowed to see it.

## Architecture

Folio is a **modular monolith**: one Django project, one database, several apps with a strict,
acyclic dependency graph.

```
level 0   accounts
level 1   documents    → accounts
level 2   budget       → accounts, documents     (budget and inventory never import each other)
          inventory    → accounts, documents
level 3   projects     → accounts, documents, inventory
```

`common/` (shared validators, no model) sits below every app. Rules that keep the graph clean:

- an app never writes to another app's models: it calls a public function in
  `<app>/services/`, inside `transaction.atomic()`;
- business logic lives in `<app>/services/`; admin pages, forms and dashboards only call
  services;
- money is always `Decimal` (`max_digits=10, decimal_places=2`, `ROUND_HALF_UP`), never `float`;
- uploaded files are private: Django serves them to logged-in staff users only.

## Stack

| Component | Version |
|---|---|
| Python | 3.15 |
| Django | 6.1 |
| django-unfold | 0.112 (pinned `<0.113`) |
| django-environ | 0.14 |
| Pillow | 13.0 |
| Gunicorn + WhiteNoise | 27.0 / 6.12 (production) |
| SQLite | WAL mode, foreign keys on |
| Poetry | 2.4 |
| pytest + pytest-django | 9.2 / 4.14 (development only) |

Exact versions are locked in `poetry.lock`.

## Development setup

Requirements: Python 3.15 and Poetry.

```sh
poetry install                                    # virtualenv in .venv/
cp .env.example .env                              # then set SECRET_KEY to a random value
poetry run python manage.py migrate
poetry run python manage.py createsuperuser
poetry run python manage.py runserver             # http://127.0.0.1:8000/admin/
```

Settings are read from the environment (or `.env`) by `django-environ`; see `.env.example`
for the full list. Main variables:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Required |
| `DEBUG` | `True` in development only |
| `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | Host names (origins with scheme, needed behind HTTPS) |
| `DATABASE_PATH`, `MEDIA_ROOT` | Optional in development; never set them in production (the image points them to its volumes) |
| `FOLIO_HOST`, `FOLIO_PORT` | Port published by `docker-compose.yml` (default `127.0.0.1:8000`) |

No seed data is provided, on purpose: real data is entered by hand after deployment, and
fictitious data only lives in the tests.

## Tests

```sh
poetry run pytest                                       # whole suite (in-memory SQLite)
poetry run pytest budget                                # one app
poetry run python manage.py check
poetry run python manage.py makemigrations --check --dry-run   # no missing migration
```

The suite has about 770 tests. Tests that upload files use a temporary `MEDIA_ROOT`.

## Deployment (Podman)

Production runs in a container: Gunicorn serves the app, WhiteNoise the static files, and
`migrate` runs at each start. The image is built from `python:3.15-slim-trixie`, runs as a
non-root user, and keeps all data in two named volumes:

| Volume | Mounted at | Content |
|---|---|---|
| `folio_db` | `/data/db` | SQLite database (with its `-wal` / `-shm` files) |
| `folio_media` | `/data/media` | Uploaded files |

The port is published on `127.0.0.1` only; expose it on your private network with a reverse
proxy such as `tailscale serve`.

This setup has been tested with **Podman and podman-compose** (behind `podman compose`); Docker
Compose has not been tested. If the `docker-compose` plugin is also installed, force
podman-compose:

```sh
export PODMAN_COMPOSE_PROVIDER=podman-compose
```

First start, from the repository root (with a `.env` holding at least `SECRET_KEY`,
`DEBUG=False`, `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`):

```sh
podman compose up -d --build --force-recreate
podman compose logs folio
podman compose exec folio python manage.py createsuperuser
```

`--force-recreate` matters: without it, podman-compose restarts the existing container on the
old image after a rebuild.

### Backup and restore

```sh
sh scripts/backup_db.sh                               # service must be running
sh scripts/restore_backup.sh backups/<date>_<time>    # into empty volumes only
podman compose up -d
```

- **Backup** copies the database while it runs (SQLite online backup API, checked with
  `PRAGMA integrity_check`) and archives the media folder into `backups/<date>_<time>/`
  (`db.sqlite3`, `media.tar`).
- **Restore** refuses non-empty volumes, so it never overwrites anything. Do not run `up`
  before restoring: it would create an empty database.

Never run `podman compose down -v` on a server: it deletes both volumes.

The full update and rollback procedure is in [`docs/DEPLOIEMENT.md`](docs/DEPLOIEMENT.md)
(in French).

## Autonomous ticket workflow

Most of the `inventory` and `projects` extensions were implemented by
[Claude Code](https://claude.com/claude-code) agents, one reviewed ticket at a time:

1. A ticket (template: `tasks/TEMPLATE.md`) is approved and placed in `tasks/queue/`.
2. `scripts/run_queue.py` creates a git worktree on a branch `agent/<ticket>`, runs
   `claude -p` on it, re-runs `pytest` itself, commits on the branch and writes a review summary.
3. The author reviews the branch and merges it. The agent never pushes and never commits to
   `master`.

The runner refuses to start if `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` is set. The
roadmap of tickets is in [`docs/ROADMAP.md`](docs/ROADMAP.md), the rules followed by the agent
in [`CLAUDE.md`](CLAUDE.md).

## License

Released under the [MIT License](LICENSE).
