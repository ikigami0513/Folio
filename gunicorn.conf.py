"""Gunicorn settings, loaded automatically when ``gunicorn`` starts from the project root.

Only the HTTP server is configured here; every Django setting stays in
``config/settings.py``. Bind address and worker count come from the environment,
so the same file serves a local check (loopback) and the container (all interfaces).
"""
import os

# Same module as WSGI_APPLICATION: plain `gunicorn` needs no argument.
wsgi_app = "config.wsgi:application"

# Loopback by default: a local run is never reachable from the network by mistake.
# The container will set GUNICORN_BIND=0.0.0.0:8000 so Tailscale can reach it.
bind = [os.environ.get("GUNICORN_BIND", "127.0.0.1:8000")]

# A two-person household: two sync workers are plenty, and few concurrent writers
# keep SQLite's single write lock uncontended.
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))

# Access and error logs on stdout / stderr, collected by the container runtime.
accesslog = "-"
errorlog = "-"

# No runtime control socket (gunicornc): restarts go through the container runtime,
# and the unprivileged container user has no home folder to hold it.
control_socket_disable = True
