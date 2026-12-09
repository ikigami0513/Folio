#!/bin/sh
# Container start-up: bring the database schema up to date, then run the given command
# (Gunicorn by default, from the Dockerfile's CMD).
# Static files are collected at build time; migrations need the database volume,
# which only exists once the container runs.
set -eu

python manage.py migrate --noinput

# exec replaces this shell: the command becomes PID 1 and receives the runtime's SIGTERM,
# so Gunicorn finishes in-flight requests before stopping.
exec "$@"
