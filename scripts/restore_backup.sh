#!/bin/sh
# Restore a backup made by scripts/backup_db.sh into new, empty volumes.
#
# Usage, on the host, with the folio image already built:
#   sh scripts/restore_backup.sh backups/<date>_<time>
# Optional environment variable:
#   COMPOSE     compose command (default: "podman compose"; "docker compose" also works)
#
# Volumes that already hold data are refused: this script never overwrites anything.
# It also means the application cannot be running on them, and that no leftover
# -wal / -shm file can be replayed on top of the restored database.
# Start the application afterwards: its entrypoint then migrates the restored database.
set -eu

if [ $# -ne 1 ]; then
    echo "usage: sh scripts/restore_backup.sh <backup folder>" >&2
    exit 2
fi

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
compose=${COMPOSE:-podman compose}

# Resolved before the cd below: the argument may be relative to the caller's folder.
if ! backup=$(CDPATH= cd -- "$1" && pwd); then
    exit 1
fi
for file in db.sqlite3 media.tar; do
    if [ ! -s "$backup/$file" ]; then
        echo "restore_backup: $backup/$file is missing or empty" >&2
        exit 1
    fi
done
# Read the archive to its end now, before anything is written.
tar -tf "$backup/media.tar" >/dev/null

cd "$project_dir"

# One-off container on the service's volumes (created, owned by folio, when missing).
# --entrypoint sh: neither migrate nor Gunicorn runs, nothing else opens the database.
# -T: no TTY, which would alter the bytes sent on standard input.
in_container() {
    $compose run --rm --no-deps -T --entrypoint sh folio -c "$1" >/dev/null
}

# 1. Refuse volumes in use. </dev/null: this container must not read the caller's input.
in_container '
if [ -n "$(ls -A "$(dirname "$DATABASE_PATH")")" ] || [ -n "$(ls -A "$MEDIA_ROOT")" ]; then
    echo "restore_backup: the volumes already hold data, nothing was changed" >&2
    exit 1
fi
' </dev/null

# 2. Media first, database last: if a step fails, the application never starts on a
#    database whose files are missing. Extracted as folio, who then owns every file.
in_container 'tar -C "$MEDIA_ROOT" -xf -' < "$backup/media.tar"

# 3. Database: written under a temporary name, checked, renamed only if it is sound.
in_container '
set -eu
trap '\''rm -f "$DATABASE_PATH.partial"*'\'' EXIT
cat > "$DATABASE_PATH.partial"
python - <<"PYTHON"
import os
import sqlite3
import sys

connection = sqlite3.connect(os.environ["DATABASE_PATH"] + ".partial")
result = connection.execute("PRAGMA integrity_check").fetchone()[0]
if result != "ok":
    sys.exit(f"integrity_check failed: {result}")
# Fails if this is a sound SQLite file but not a Folio database.
connection.execute("SELECT 1 FROM django_migrations LIMIT 1")
connection.close()
PYTHON
mv "$DATABASE_PATH.partial" "$DATABASE_PATH"
' < "$backup/db.sqlite3"

echo "restored: $backup (start the application: $compose up -d)"
