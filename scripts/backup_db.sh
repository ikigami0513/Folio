#!/bin/sh
# Hot backup of Folio's data, taken while the application keeps running:
# a consistent copy of the SQLite database and a tar archive of the media files,
# both read through the running container, into backups/<date>_<time>/ on the host.
#
# Usage, on the host, from anywhere:
#   sh scripts/backup_db.sh
# Optional environment variables:
#   BACKUP_DIR  folder receiving the timestamped backups (default: backups/ in the project)
#   COMPOSE     compose command (default: "podman compose"; "docker compose" also works)
#
# Nothing is written into the container or the volumes: each file travels on the
# standard output of `compose exec` and is written on the host by this shell, as the
# user running the script. The script prints the path of the finished backup.
set -eu

# Backups hold the household's personal data: readable by their owner only.
umask 077

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
backup_root=${BACKUP_DIR:-$project_dir/backups}
compose=${COMPOSE:-podman compose}
target=$backup_root/$(date +%Y-%m-%d_%H%M%S)
partial=$target.partial

# compose finds docker-compose.yml (project "folio") and .env in the project folder.
cd "$project_dir"

# exec needs the running service: stop here with a clear message rather than
# leaving an empty backup behind.
if ! $compose exec -T folio true >/dev/null 2>&1; then
    echo "backup_db: the folio service is not running (start it: $compose up -d)" >&2
    exit 1
fi

mkdir -p "$backup_root"
# No -p here: two runs in the same second must not write into the same folder.
mkdir "$partial"
# On any failure below, remove the half-written folder: it must never pass for a backup.
trap 'rm -rf -- "$partial"' EXIT

# 1. Database first: a document uploaded during the backup then only adds an orphan
#    file to media.tar, never a database row whose file is missing.
#    The SQLite online backup API copies a consistent snapshot (committed rows still
#    in the -wal file included), inside the container, as the folio user.
$compose exec -T folio python -c '
import os
import sqlite3
import sys

path = os.environ["DATABASE_PATH"]
# mode=ro: never write to the live database, and fail rather than create a missing one.
source = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
copy = sqlite3.connect(":memory:")
source.backup(copy)
result = copy.execute("PRAGMA integrity_check").fetchone()[0]
if result != "ok":
    sys.exit(f"integrity_check failed: {result}")
sys.stdout.buffer.write(copy.serialize())
' > "$partial/db.sqlite3"

# 2. Media files, as an uncompressed tar: the image has no gzip, and PDFs and photos
#    are already compressed. Single quotes: $MEDIA_ROOT is expanded in the container.
$compose exec -T folio sh -c 'tar -C "$MEDIA_ROOT" -cf - .' > "$partial/media.tar"

# Cheap check, on the host, that the archive can be read to the end.
tar -tf "$partial/media.tar" >/dev/null

# Renamed only once everything is written: a folder without .partial is complete.
mv -- "$partial" "$target"
trap - EXIT
echo "$target"
