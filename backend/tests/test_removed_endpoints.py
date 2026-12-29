"""
tests/test_removed_endpoints.py
================================
The maintenance endpoints could be called by anyone, so they were removed.
These tests make sure they do not come back.
"""

import pytest
from rest_framework.test import APIClient

from ingestor.models import Client

REMOVED_PATHS = [
    "/api/run-migrations/",
    "/api/seed-status/",
    "/api/delete-all/",
    "/api/fix-clients/",
]


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["get", "post", "delete", "options"])
@pytest.mark.parametrize("path", REMOVED_PATHS)
def test_maintenance_endpoint_returns_404(path, method):
    # delete-all used to answer 404 when client 1 was missing, so make sure it exists.
    Client.objects.create(pk=1, name="Acme", slug="acme")
    response = getattr(APIClient(), method)(path)
    assert response.status_code == 404
