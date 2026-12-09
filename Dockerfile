# Folio production image: Gunicorn + WhiteNoise, data in volumes under /data.
# Works with both `docker build` and `podman build`.

# One place for the base image: both stages must use the same Python, because the
# virtualenv built in the first one points to its interpreter (/usr/local/bin/python3.15).
# Fully qualified name: Podman refuses or prompts on short names like "python:3.15".
ARG PYTHON_IMAGE=docker.io/library/python:3.15-slim-trixie

# ---- Build stage: Poetry installs the locked dependencies into /app/.venv. ----
FROM ${PYTHON_IMAGE} AS build

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    POETRY_NO_INTERACTION=1

# Same Poetry as the one that wrote poetry.lock.
RUN pip install "poetry==2.4.3"

WORKDIR /app
# Dependency files only: this layer is rebuilt when they change, not on every code edit.
# poetry.toml (virtualenvs.in-project) puts the virtualenv in /app/.venv.
COPY pyproject.toml poetry.lock poetry.toml ./
RUN poetry install --only main

# ---- Runtime stage: no Poetry, no build tools, only the virtualenv and the code. ----
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:${PATH}" \
    DATABASE_PATH=/data/db/db.sqlite3 \
    MEDIA_ROOT=/data/media \
    GUNICORN_BIND=0.0.0.0:8000

# Unprivileged user with a fixed UID, owner of the data folders only (never of the code).
# The database gets a whole folder: WAL mode writes db.sqlite3-wal and -shm next to it.
RUN useradd --uid 1000 --user-group --no-create-home --shell /usr/sbin/nologin folio \
    && mkdir -p /data/db /data/media \
    && chown folio:folio /data/db /data/media

WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY . .

# Static files only change with the code: collected once, into the image.
# The key is set for this command only; at runtime a missing SECRET_KEY must still fail.
RUN SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput

USER folio
EXPOSE 8000

ENTRYPOINT ["sh", "/app/scripts/entrypoint.sh"]
CMD ["gunicorn"]
