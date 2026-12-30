"""Who may see and change what: login, the read-only demo account and the borders between clients."""

import io
import re
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.urls import get_resolver
from django.utils import timezone
from knox.models import AuthToken
from rest_framework.test import APIClient

from ingestor.models import ActivityRow, AuditLog, Client, Membership, RawUpload

PASSWORD = "a test password"
OPEN_PATHS = {"api/login/", "api/demo-login/"}
SAP_CSV = "WERKS,MATNR,MENGE,MEINS,BLDAT,BUDAT,BKTXT\nIN01,FUL-001,500,L,20241231,20250103,Diesel Mumbai\n"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def empty_throttle_cache():
    cache.clear()


def member(username, client, can_edit):
    user = get_user_model().objects.create_user(username, password=PASSWORD)
    Membership.objects.create(user=user, client=client, can_edit=can_edit)
    return user


def signed_in(user):
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user)[1]}")
    return api


def add_row(client):
    upload = RawUpload.objects.create(client=client, uploaded_by_id=1, source_system="sap_csv", raw_payload={})
    return ActivityRow.objects.create(
        client=client, raw_upload=upload, quantity=1, unit="litres", scope=1, category="stationary_combustion", co2e_kg=7
    )


@pytest.fixture
def acme():
    return Client.objects.create(name="Acme", slug="acme")


@pytest.fixture
def other():
    """Another client with one row. Nobody from Acme may see or change it."""
    client = Client.objects.create(name="Other", slug="other")
    add_row(client)
    return client


@pytest.fixture
def analyst(acme):
    return signed_in(member("ana", acme, can_edit=True))


@pytest.fixture
def viewer(acme):
    return signed_in(member("vic", acme, can_edit=False))


def upload(api, **extra):
    file = io.BytesIO(SAP_CSV.encode())
    file.name = "sap.csv"
    return api.post("/api/upload/", {"file": file, "source_type": "SAP", **extra}, format="multipart")


# --- Login ---------------------------------------------------------------------------------------


def test_every_api_address_needs_a_login():
    """Reads the URL configuration, so a new address can't be forgotten."""
    paths = {str(pattern.pattern) for pattern in get_resolver().url_patterns if str(pattern.pattern).startswith("api/")}
    assert len(paths - OPEN_PATHS) >= 9
    for path in paths - OPEN_PATHS:
        for method in ("get", "post", "patch"):
            response = getattr(APIClient(), method)("/" + re.sub(r"<[^>]+>", "1", path))
            assert response.status_code == 401, (method, path)


def test_login_returns_a_working_token(acme):
    member("ana", acme, can_edit=True)
    response = APIClient().post("/api/login/", {"username": "ana", "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["client"] == "Acme" and response.json()["can_edit"] is True
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {response.json()['token']}")
    assert api.get("/api/me/").json() == {"username": "ana", "client": "Acme", "can_edit": True}


@pytest.mark.parametrize("body", [{"username": "ana", "password": "wrong"}, {"username": "nobody", "password": PASSWORD}])
def test_a_wrong_login_does_not_say_what_was_wrong(acme, body):
    member("ana", acme, can_edit=True)
    response = APIClient().post("/api/login/", body)
    assert response.status_code == 401
    assert response.json() == {"error": "Wrong username or password."}


def test_login_attempts_are_limited_per_username(acme):
    member("ana", acme, can_edit=True)
    codes = [
        APIClient().post("/api/login/", {"username": "ana", "password": "x"}, HTTP_X_FORWARDED_FOR=f"10.0.0.{n}").status_code
        for n in range(11)
    ]
    assert codes == [401] * 10 + [429]


@pytest.mark.parametrize("body", [[], "text", {"username": ["a"]}, {}])
def test_a_malformed_login_is_a_client_error(body):
    assert APIClient().post("/api/login/", body, format="json").status_code == 400


def test_the_username_limit_ignores_upper_case():
    codes = [APIClient().post("/api/login/", {"username": name, "password": "x"}).status_code for name in ["ana", "ANA"] * 6]
    assert codes.count(429) == 2


def test_demo_logins_are_limited_for_everyone_together():
    """A limit per address could be avoided with a different X-Forwarded-For header each time."""
    call_command("seed_mock_data", stdout=io.StringIO())
    codes = [APIClient().post("/api/demo-login/", HTTP_X_FORWARDED_FOR=f"10.0.0.{n}").status_code for n in range(61)]
    assert codes == [200] * 60 + [429]


def test_a_new_token_ends_after_ten_hours(acme):
    token = AuthToken.objects.create(member("ana", acme, can_edit=True))[0]
    assert timedelta(hours=9, minutes=59) < token.expiry - timezone.now() <= timedelta(hours=10)


@pytest.mark.parametrize(
    ("origin", "allowed"), [("https://breathe-esg-ingestor.vercel.app", True), ("https://example.org", False)]
)
def test_only_the_frontend_may_call_the_api_from_a_browser(origin, allowed):
    assert APIClient().get("/", HTTP_ORIGIN=origin).has_header("Access-Control-Allow-Origin") is allowed


def test_an_expired_token_is_refused(acme):
    user = member("ana", acme, can_edit=True)
    api = signed_in(user)
    AuthToken.objects.filter(user=user).update(expiry=timezone.now() - timedelta(seconds=1))
    assert api.get("/api/me/").status_code == 401


def test_logout_ends_only_this_session(acme):
    user = member("vic", acme, can_edit=False)
    first, second = signed_in(user), signed_in(user)
    assert first.post("/api/logout/").status_code == 204
    assert first.get("/api/me/").status_code == 401
    assert second.get("/api/me/").status_code == 200


def test_a_user_without_a_client_sees_nothing():
    api = signed_in(get_user_model().objects.create_user("new", password=PASSWORD))
    for path in ("rows", "summary", "audit-log"):
        assert api.get(f"/api/{path}/").status_code == 403


# --- Read-only accounts ----------------------------------------------------------------------------


def test_a_viewer_can_look_at_everything_but_change_nothing(viewer, acme):
    row = add_row(acme)
    for path in ("rows", "summary", "audit-log", "me"):
        assert viewer.get(f"/api/{path}/").status_code == 200
    changes = [
        upload(viewer),
        viewer.patch(f"/api/rows/{row.pk}/approve/"),
        viewer.patch(f"/api/rows/{row.pk}/reject/", {"reason": "no"}),
        viewer.post("/api/rows/bulk-approve/", {"row_ids": [row.pk]}, format="json"),
    ]
    assert [response.status_code for response in changes] == [403] * 4
    row.refresh_from_db()
    assert row.status == "PENDING" and ActivityRow.objects.count() == 1 and not AuditLog.objects.exists()


def test_the_demo_login_needs_no_password_and_is_read_only():
    call_command("seed_mock_data", stdout=io.StringIO())
    response = APIClient().post("/api/demo-login/")
    assert response.json()["can_edit"] is False
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {response.json()['token']}")
    assert api.get("/api/summary/").json()["total_rows"] == 60
    assert upload(api).status_code == 403


def test_the_demo_login_never_opens_an_account_that_can_edit(acme):
    assert APIClient().post("/api/demo-login/").status_code == 404
    member("demo", acme, can_edit=True)
    assert APIClient().post("/api/demo-login/").status_code == 404


# --- Borders between clients -------------------------------------------------------------------------


def test_lists_and_totals_show_only_the_own_client(analyst, acme, other):
    add_row(acme)
    assert [row["kgco2e"] for row in analyst.get("/api/rows/").json()["results"]] == ["7.0000"]
    assert analyst.get("/api/summary/").json()["total_rows"] == 1
    upload(signed_in(member("olli", other, can_edit=True)))
    assert analyst.get("/api/audit-log/").json()["count"] == 0


def test_a_client_id_is_checked_wherever_it_is(analyst, acme, other):
    row = add_row(acme)
    assert analyst.get(f"/api/rows/?client_id={other.pk}&client_id={acme.pk}").status_code == 403
    body = {"row_ids": [row.pk], "client_id": other.pk}
    assert analyst.post("/api/rows/bulk-approve/", body, format="json").status_code == 403


def test_asking_for_another_or_an_unknown_client_is_an_error(analyst, acme, other):
    for client_id in (other.pk, 99999, "abc", f"{acme.pk}0"):
        for path in ("rows", "summary", "audit-log"):
            assert analyst.get(f"/api/{path}/", {"client_id": client_id}).status_code == 403
        assert upload(analyst, client_id=client_id).status_code == 403
    assert ActivityRow.objects.count() == 1


def test_an_upload_goes_to_the_client_of_the_user(analyst, acme, other):
    assert upload(analyst).status_code == 200
    assert upload(analyst, client_id=acme.pk).status_code == 200
    assert ActivityRow.objects.filter(client=acme).count() == 2


def test_rows_of_another_client_cannot_be_reviewed(analyst, other):
    row = ActivityRow.objects.get(client=other)
    assert analyst.patch(f"/api/rows/{row.pk}/approve/").status_code == 404
    assert analyst.patch(f"/api/rows/{row.pk}/reject/", {"reason": "no"}).status_code == 404
    response = analyst.post("/api/rows/bulk-approve/", {"row_ids": [row.pk]}, format="json")
    assert response.json() == {"approved": 0, "skipped": 1}
    row.refresh_from_db()
    assert row.status == "PENDING"


# --- Accounts made by the seed commands ----------------------------------------------------------------


@pytest.fixture
def old_analyst():
    """The account of earlier versions: a superuser whose password was printed in the README."""
    return get_user_model().objects.create_superuser("analyst", password="demo1234")


@pytest.mark.parametrize("command", ["load_sample_data", "seed_mock_data"])
def test_the_published_password_stops_working(old_analyst, command):
    AuthToken.objects.create(old_analyst)
    call_command(command, stdout=io.StringIO())
    call_command(command, stdout=io.StringIO())
    old_analyst.refresh_from_db()
    assert not old_analyst.has_usable_password()
    assert not old_analyst.is_superuser and not old_analyst.is_staff
    assert old_analyst.membership.can_edit
    assert not AuthToken.objects.filter(user=old_analyst).exists()


def test_the_published_password_stops_working_on_a_server_that_already_has_data(old_analyst):
    Client.objects.create(name="Breathe Demo Corp", slug="breathe-demo-corp")
    call_command("seed_mock_data", stdout=io.StringIO())
    assert APIClient().post("/api/login/", {"username": "analyst", "password": "demo1234"}).status_code == 401
    assert APIClient().post("/api/demo-login/").status_code == 200


def test_the_analyst_password_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("ANALYST_PASSWORD", PASSWORD)
    output = io.StringIO()
    call_command("seed_mock_data", stdout=output)
    assert APIClient().post("/api/login/", {"username": "analyst", "password": PASSWORD}).status_code == 200
    assert PASSWORD not in output.getvalue()


def test_the_published_password_is_refused_as_a_new_one(monkeypatch):
    monkeypatch.setenv("ANALYST_PASSWORD", "demo1234")
    call_command("seed_mock_data", stdout=io.StringIO())
    assert not get_user_model().objects.get(username="analyst").has_usable_password()


def test_a_password_set_by_hand_survives_a_restart():
    call_command("seed_mock_data", stdout=io.StringIO())
    analyst = get_user_model().objects.get(username="analyst")
    analyst.set_password(PASSWORD)
    analyst.save()
    call_command("seed_mock_data", stdout=io.StringIO())
    analyst.refresh_from_db()
    assert analyst.check_password(PASSWORD)


def test_a_new_password_from_the_environment_ends_old_sessions(monkeypatch):
    monkeypatch.setenv("ANALYST_PASSWORD", PASSWORD)
    call_command("seed_mock_data", stdout=io.StringIO())
    api = signed_in(get_user_model().objects.get(username="analyst"))
    call_command("seed_mock_data", stdout=io.StringIO())
    assert api.get("/api/me/").status_code == 200
    monkeypatch.setenv("ANALYST_PASSWORD", "another password")
    call_command("seed_mock_data", stdout=io.StringIO())
    assert api.get("/api/me/").status_code == 401


def test_demo_data_from_before_the_factor_fix_is_loaded_again():
    call_command("seed_mock_data", stdout=io.StringIO())
    ActivityRow.objects.update(emission_factor_ref=None)
    call_command("seed_mock_data", stdout=io.StringIO())
    assert ActivityRow.objects.count() == 60
    assert not ActivityRow.objects.filter(co2e_kg__isnull=False, emission_factor_ref=None).exists()


@pytest.mark.parametrize("command", ["load_sample_data", "seed_mock_data"])
def test_reset_reloads_the_sample_client_and_leaves_others_alone(command, other):
    call_command(command, stdout=io.StringIO())
    before = set(ActivityRow.objects.exclude(client=other).values_list("pk", flat=True))
    colleague = member("carl", Client.objects.exclude(pk=other.pk).get(), can_edit=True)
    call_command(command, "--reset", stdout=io.StringIO())
    after = set(ActivityRow.objects.exclude(client=other).values_list("pk", flat=True))
    assert len(after) == len(before) and not after & before
    assert ActivityRow.objects.filter(client=other).count() == 1
    colleague.refresh_from_db()
    assert colleague.membership.client.activity_rows.count() == len(after)


# --- Other behaviour --------------------------------------------------------------------------------------


def test_the_health_check_shows_no_details():
    response = APIClient().get("/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_the_health_check_notices_a_dead_database(monkeypatch):
    def fail(*args, **kwargs):
        raise DatabaseError("password=secret")

    monkeypatch.setattr(connection, "cursor", fail)
    response = APIClient().get("/")
    assert response.status_code == 503 and "secret" not in response.content.decode()


def test_a_failed_upload_leaves_no_rows(analyst, monkeypatch):
    calls = []

    def fail_on_second_row(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("secret detail")
        return create(*args, **kwargs)

    create = AuditLog.objects.create
    monkeypatch.setattr(AuditLog.objects, "create", fail_on_second_row)
    file = io.BytesIO((SAP_CSV + SAP_CSV.splitlines()[1] + "\n").encode())
    file.name = "sap.csv"
    response = analyst.post("/api/upload/", {"file": file, "source_type": "SAP"}, format="multipart")
    assert response.status_code == 400
    assert "secret detail" not in str(response.json())
    assert not ActivityRow.objects.exists() and not RawUpload.objects.exists()
