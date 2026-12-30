"""
config/urls.py
================
Root URL configuration for Breathe ESG Ingestor.
"""

import logging

from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.urls import path
from knox.views import LogoutView

from ingestor.auth_views import DemoLoginView, LoginView, MeView
from ingestor.views import (
    AuditLogView,
    ApproveRowView,
    BulkApproveView,
    RejectRowView,
    RowListView,
    SummaryView,
    UploadView,
)

logger = logging.getLogger("ingestor")


def health_check(request):
    """Open to everyone, so it only says whether the server and its database answer."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        logger.exception("Health check: the database does not answer")
        return JsonResponse({"status": "database error"}, status=503)
    return JsonResponse({"status": "ok"})


urlpatterns = [
    # Health check — root path
    path("", health_check, name="health-check"),

    # Accounts. Only these two logins are open, everything else under api/ needs a token.
    path("api/login/",      LoginView.as_view(),     name="api-login"),
    path("api/demo-login/", DemoLoginView.as_view(), name="api-demo-login"),
    path("api/logout/",     LogoutView.as_view(),    name="api-logout"),
    path("api/me/",         MeView.as_view(),        name="api-me"),

    # Upload
    path("api/upload/", UploadView.as_view(), name="api-upload"),

    # Row listing
    path("api/rows/", RowListView.as_view(), name="api-rows-list"),

    # Bulk approve 
    path("api/rows/bulk-approve/", BulkApproveView.as_view(), name="api-rows-bulk-approve"),

    path("api/rows/<int:pk>/approve/", ApproveRowView.as_view(), name="api-rows-approve"),
    path("api/rows/<int:pk>/reject/",  RejectRowView.as_view(),  name="api-rows-reject"),

    # Summary & audit
    path("api/summary/",   SummaryView.as_view(),  name="api-summary"),
    path("api/audit-log/", AuditLogView.as_view(), name="api-audit-log"),
]
