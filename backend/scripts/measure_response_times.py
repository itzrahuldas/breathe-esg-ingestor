"""Measure how long the API takes with 10,000 stored rows.

Run from the backend folder with an empty database:
    DATABASE_URL=postgres://postgres@localhost:5433/postgres python scripts/measure_response_times.py

The requests go through Django's test client: URL, login, database and JSON are included, the web
server and the network are not. The script stops if the database already holds clients.
"""

import io
import logging
import os
import platform
import statistics
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import django

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402
from knox.models import AuthToken  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from ingestor.factors import load_factors  # noqa: E402
from ingestor.models import ActivityRow, AuditLog, Client, Membership, PlantCode, RawUpload  # noqa: E402

ROWS, REPEATS, UPLOAD_ROWS = 10_000, 100, 500


def fill() -> APIClient:
    client = Client.objects.create(name="Measured", slug="measured")
    PlantCode.objects.create(client=client, code="IN01", site_name="Mumbai Plant", country="IN")
    factor = load_factors()["diesel_litres"]
    uploads = RawUpload.objects.bulk_create(
        RawUpload(client=client, uploaded_by_id=1, source_system="sap_csv", raw_payload={"MENGE": n}) for n in range(ROWS)
    )
    rows = ActivityRow.objects.bulk_create(
        ActivityRow(
            client=client, raw_upload=upload, document_date=date(2025, 1, 1) + timedelta(days=n % 365), quantity=n,
            unit="litres", scope=1 + n % 3, category="stationary_combustion", emission_factor=factor.value,
            emission_factor_ref=factor, co2e_kg=n * factor.value, status="FLAGGED" if n % 5 == 0 else "PENDING",
            is_flagged=n % 5 == 0,
        )
        for n, upload in enumerate(uploads)
    )
    AuditLog.objects.bulk_create(AuditLog(client=client, activity_row=row, actor_id=1, action="UPLOADED") for row in rows)
    user = get_user_model().objects.create_user("measure")
    Membership.objects.create(user=user, client=client, can_edit=True)
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user)[1]}")
    return api


def upload(api: APIClient):
    lines = ["WERKS,MATNR,MENGE,MEINS,BLDAT,BUDAT,BKTXT"] + ["IN01,FUL-001,500,L,20250101,20250103,Diesel"] * UPLOAD_ROWS
    file = io.BytesIO("\n".join(lines).encode())
    file.name = "sap.csv"
    return api.post("/api/upload/", {"file": file, "source_type": "SAP"}, format="multipart")


def measure(name: str, call, repeats: int) -> str:
    call()  # the first call is slower and doesn't count
    with CaptureQueriesContext(connection) as captured:
        assert call().status_code == 200
    queries = len(captured)  # read now, because the next request empties the list
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        call()
        times.append((time.perf_counter() - start) * 1000)
    slow = statistics.quantiles(times, n=20)[18]
    return f"| {name} | {queries:,} | {statistics.median(times):,.0f} ms | {slow:,.0f} ms |"


def main() -> None:
    logging.disable(logging.CRITICAL)
    call_command("migrate", verbosity=0)
    if Client.objects.exists():
        raise SystemExit("This database already holds clients. Use an empty one.")
    api = fill()
    print(f"{ROWS:,} rows, {REPEATS} requests each, {connection.vendor}, Python {platform.python_version()}\n")
    print("| Request | Database queries | Median | 95% are faster than |\n|---|---:|---:|---:|")
    print(measure("`GET /api/summary/`", lambda: api.get("/api/summary/"), REPEATS))
    print(measure("`GET /api/rows/` (50 rows)", lambda: api.get("/api/rows/"), REPEATS))
    print(measure("`GET /api/rows/?status=FLAGGED`", lambda: api.get("/api/rows/?status=FLAGGED"), REPEATS))
    print(measure("`GET /api/audit-log/` (100 entries)", lambda: api.get("/api/audit-log/"), REPEATS))
    print(measure(f"`POST /api/upload/` ({UPLOAD_ROWS} SAP rows)", lambda: upload(api), 5))


if __name__ == "__main__":
    main()
