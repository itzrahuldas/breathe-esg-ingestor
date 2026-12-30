"""Bad input gets a clear answer, never a crash. And two people can't undo each other's review."""

import io
from threading import Barrier, Thread

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from knox.models import AuthToken
from rest_framework.test import APIClient

from ingestor.models import ActivityRow, AuditLog, Client, Membership, RawUpload


@pytest.fixture
def acme(db):
    return Client.objects.create(name="Acme", slug="acme")


@pytest.fixture
def api(acme):
    user = get_user_model().objects.create_user("ana")
    Membership.objects.create(user=user, client=acme, can_edit=True)
    client = APIClient(raise_request_exception=False)
    client.credentials(HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user)[1]}")
    return client


def add_rows(client, count):
    upload = RawUpload.objects.create(client=client, uploaded_by_id=1, source_system="sap_csv", raw_payload={})
    return ActivityRow.objects.bulk_create(
        ActivityRow(client=client, raw_upload=upload, quantity=1, unit="kg", scope=1, category="x") for _ in range(count)
    )


@pytest.mark.parametrize(
    "query",
    [
        "rows/?scope=abc", "rows/?scope=1.5", "rows/?scope=7", "rows/?date_from=abc", "rows/?date_to=2024-02-30",
        "rows/?status=%00", "rows/?status=GONE", "rows/?source_type=ORACLE", "rows/?is_flagged=maybe",
        "audit-log/?row_id=abc", "audit-log/?row_id=99999999999999999999",
    ],
)
def test_a_bad_filter_is_a_client_error(api, query):
    response = api.get(f"/api/{query}")
    assert response.status_code == 400
    assert query.split("?")[1].split("=")[0] in response.json()["error"]


def test_empty_and_lower_case_filters_still_work(api, acme):
    add_rows(acme, 2)
    assert api.get("/api/rows/?scope=&status=pending&source_type=sap&date_from=").json()["count"] == 2


@pytest.mark.parametrize("row_ids", [[2**63], [0], ["a"], list(range(1, 1002)), "1"])
def test_bad_row_ids_are_a_client_error(api, row_ids):
    assert api.post("/api/rows/bulk-approve/", {"row_ids": row_ids}, format="json").status_code == 400


def test_a_source_type_sent_as_a_file_is_a_client_error(api):
    files = {"file": SimpleUploadedFile("a.csv", b"x"), "source_type": SimpleUploadedFile("b.csv", b"SAP")}
    assert api.post("/api/upload/", files, format="multipart").status_code == 400


@pytest.mark.parametrize(
    ("source_type", "csv"),
    [
        ("UTILITY", "meter_id,site_name,bill_from,bill_to,consumption,unit,read_type\n"
                    "METER-BANGALORE-000042,HQ,01/01/2025,31/01/2025,10,kWh,A\n"),
        ("TRAVEL", "booking_id,travel_type,travel_date,ground_km,transport_mode\n"
                   "CONCUR-2024-000117,GROUND,2025-01-01,9,TAXI\n"),
    ],
)
def test_long_meter_and_booking_numbers_fit(api, source_type, csv):
    """Only PostgreSQL checks the length, so this test matters in CI."""
    file = io.BytesIO(csv.encode())
    file.name = "a.csv"
    assert api.post("/api/upload/", {"file": file, "source_type": source_type}, format="multipart").status_code == 200


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="SQLite has no row locks")
def test_of_two_reviews_at_the_same_moment_only_one_counts(api, acme):
    rows = add_rows(acme, 20)
    token = api._credentials
    barrier = Barrier(2)

    def review(action, body):
        client = APIClient()
        client.credentials(**token)
        for row in rows:
            barrier.wait()
            client.patch(f"/api/rows/{row.pk}/{action}/", body, format="json")
        connection.close()

    threads = [Thread(target=review, args=("approve", {})), Thread(target=review, args=("reject", {"reason": "no"}))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for row in ActivityRow.objects.all():
        action = AuditLog.objects.get(activity_row=row).action
        assert (row.status, action) in {("LOCKED", "APPROVED"), ("REJECTED", "REJECTED")}
