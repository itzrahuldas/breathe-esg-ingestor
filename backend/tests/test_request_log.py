"""Every request leaves one line in the log, without anything private."""

import re

import pytest
from django.contrib.auth import get_user_model
from knox.models import AuthToken
from rest_framework.test import APIClient

from ingestor.models import Client, Membership

pytestmark = pytest.mark.django_db


def lines(caplog):
    return [record.getMessage() for record in caplog.records if record.name == "ingestor.requests"]


def test_a_request_is_logged_with_status_time_and_user(caplog):
    user = get_user_model().objects.create_user("ana")
    Membership.objects.create(user=user, client=Client.objects.create(name="Acme", slug="acme"))
    api = APIClient()
    token = AuthToken.objects.create(user)[1]
    api.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    response = api.get("/api/rows/?status=PENDING")
    assert len(lines(caplog)) == 1
    assert re.fullmatch(rf"GET /api/rows/ 200 \d+\.\d ms user={user.pk}", lines(caplog)[0])
    assert re.fullmatch(r"app;dur=\d+\.\d", response["Server-Timing"])
    assert token not in lines(caplog)[0]


def test_a_refused_request_is_logged_without_a_user(caplog):
    APIClient().get("/api/summary/")
    assert re.fullmatch(r"GET /api/summary/ 401 \d+\.\d ms user=-", lines(caplog)[0])


def test_a_crash_is_logged_as_500(caplog, monkeypatch):
    def crash(*args):
        raise RuntimeError("broken")

    monkeypatch.setattr("ingestor.auth_views.authenticate", crash)
    api = APIClient(raise_request_exception=False)
    assert api.post("/api/login/", {"username": "ana", "password": "x"}).status_code == 500
    assert lines(caplog)[0].startswith("POST /api/login/ 500 ")


def test_an_address_cannot_fake_a_second_line(caplog):
    APIClient().get("/x%0A2026-01-01 GET /api/rows/ 200")
    assert len(lines(caplog)) == 1 and "\n" not in lines(caplog)[0]
