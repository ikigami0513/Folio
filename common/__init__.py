"""Shared, model-free helpers importable by every Folio app.

This is a plain Python package, not a Django app: it has no models, migrations
or templates, so it is deliberately absent from ``INSTALLED_APPS``. It sits
below every app in the dependency graph and must never import one of them.
"""
