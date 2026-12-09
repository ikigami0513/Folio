"""Root URL configuration: the Unfold admin is Folio's only interface."""
import re

from django.conf import settings
from django.contrib import admin
from django.urls import path, re_path
from django.views.generic import RedirectView

from config.views import serve_protected_media

urlpatterns = [
    path("", RedirectView.as_view(url="/admin/", permanent=False)),
    path("admin/", admin.site.urls),
    # Uploaded files are private: admin_view sends anyone not signed in to the admin
    # (active staff user) to the login page, then back to the file. Never static():
    # it only works with DEBUG and serves files to anyone.
    re_path(
        rf"^{re.escape(settings.MEDIA_URL.lstrip('/'))}(?P<path>.+)$",
        admin.site.admin_view(serve_protected_media),
    ),
]
