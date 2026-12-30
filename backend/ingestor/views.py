"""
ingestor/views.py
==================
DRF API views for Breathe ESG Ingestor.

Every view needs a login and works on the client of the logged-in user, see access.py.

Endpoints implemented:
  POST   /api/upload/
  GET    /api/rows/
  PATCH  /api/rows/{id}/approve/
  PATCH  /api/rows/{id}/reject/
  POST   /api/rows/bulk-approve/
  GET    /api/summary/
  GET    /api/audit-log/
"""

import io
import uuid
import logging
from datetime import datetime, timezone

from django.db import transaction
from django.db.models import Count, Q, Sum
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import client_of
from .models import ActivityRow, AuditLog, Client
from .parsers.sap_parser import parse_sap_file
from .parsers.utility_parser import parse_utility_file
from .parsers.travel_parser import parse_travel_file
from .serializers import (
    ActivityRowSerializer,
    AuditLogFilterSerializer,
    AuditLogSerializer,
    BulkApproveBodySerializer,
    RejectBodySerializer,
    RowFilterSerializer,
    SummarySerializer,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_SOURCE_TYPE_MAP = {
    "SAP":     ("sap_csv",     parse_sap_file),
    "UTILITY": ("utility_csv", parse_utility_file),
    "TRAVEL":  ("travel_csv",  parse_travel_file),
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _checked_filters(serializer_class, request: Request) -> dict:
    """The filters in the address. Empty ones are ignored, a bad one gets an answer that names it."""
    filters = serializer_class(data={name: value for name, value in request.query_params.items() if value})
    if not filters.is_valid():
        name, problems = next(iter(filters.errors.items()))
        raise ValidationError({"error": f"{name}: {problems[0]}"})
    return filters.validated_data


def _locked_rows(request: Request):
    """Rows of the user's client. Other requests must wait until this transaction ends.

    Without the lock, an approval and a rejection at the same moment would both go through.
    """
    return ActivityRow.objects.select_for_update().filter(client=client_of(request)).order_by("pk")


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _approve_and_lock(row: ActivityRow, actor_id: int, client: Client) -> None:
    """
    Approve then immediately lock a single ActivityRow in one save cycle.

    Writes a single AuditLog entry capturing the full APPROVED→LOCKED
    transition so the spec's 'write before_value/after_value' requirement
    is satisfied in one atomic step.
    """
    before = {"status": row.status}
    now = _now()

    # Use queryset.update() to bypass the LOCKED guard in save() for the
    # two-step transition — we're doing it in one shot here.
    ActivityRow.objects.filter(pk=row.pk).update(
        status=ActivityRow.STATUS_LOCKED,
        reviewed_by_id=actor_id,
        reviewed_at=now,
    )

    AuditLog.objects.create(
        client=client,
        activity_row=row,
        actor_id=actor_id,
        action=AuditLog.ACTION_APPROVED,
        detail="Row approved and locked.",
        before_value=before,
        after_value={"status": ActivityRow.STATUS_LOCKED},
    )


# ===========================================================================
# POST /api/upload/
# ===========================================================================

class UploadView(APIView):
    """
    Accept a CSV file and route it to the correct parser.

    Request (multipart/form-data):
      file        — the CSV file
      source_type — 'SAP' | 'UTILITY' | 'TRAVEL'

    The rows go to the client of the logged-in user. A file is stored completely or not at all.

    Response 200:
      { "upload_id": "<uuid>", "rows_created": <int>, "rows_flagged": <int> }
    """

    parser_classes = [MultiPartParser, FormParser]

    def post(self, request: Request) -> Response:
        client = client_of(request)
        source_type = str(request.data.get("source_type", "")).strip().upper()
        uploaded_file = request.FILES.get("file")

        if not uploaded_file:
            return Response(
                {"error": "No file provided. Include a 'file' field."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if source_type not in _SOURCE_TYPE_MAP:
            return Response(
                {
                    "error": (
                        f"Invalid source_type '{source_type}'. "
                        "Must be one of: SAP, UTILITY, TRAVEL."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        _, parser_fn = _SOURCE_TYPE_MAP[source_type]
        try:
            with transaction.atomic():
                text_file = io.TextIOWrapper(uploaded_file, encoding="utf-8-sig")
                result = parser_fn(text_file, client.pk, request.user.pk)
        except Exception:  # noqa: BLE001
            logger.exception("CSV parse failed for source_type=%s", source_type)
            return Response(
                {"error": "This file could not be read. Nothing was stored. Check that it is a CSV of the chosen type."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Normalise result: sap_parser returns list[int], others return list[dict]
        if result and isinstance(result[0], dict):
            row_ids = [r["activity_row_id"] for r in result]
        else:
            row_ids = list(result)

        flagged_count = ActivityRow.objects.filter(
            pk__in=row_ids, is_flagged=True
        ).count()

        return Response(
            {
                "upload_id": str(uuid.uuid4()),  # logical batch ID for this upload
                "rows_created": len(row_ids),
                "rows_flagged": flagged_count,
            },
            status=status.HTTP_200_OK,
        )


# ===========================================================================
# GET /api/rows/
# ===========================================================================

class RowListView(APIView):
    """
    Return a paginated, filtered list of ActivityRow objects.

    Query params:
      source_type  — 'SAP' | 'UTILITY' | 'TRAVEL'
      scope        — 1 | 2 | 3
      status       — PENDING | FLAGGED | APPROVED | LOCKED | REJECTED
      is_flagged   — 'true' | 'false'
      date_from    — YYYY-MM-DD (filters on document_date)
      date_to      — YYYY-MM-DD (filters on document_date)
    """

    def get(self, request: Request) -> Response:
        qs = ActivityRow.objects.filter(client=client_of(request)).select_related("raw_upload", "emission_factor_ref")

        # --- Filters ---

        filters = _checked_filters(RowFilterSerializer, request)
        if "source_type" in filters:
            qs = qs.filter(raw_upload__source_system=_SOURCE_TYPE_MAP[filters["source_type"]][0])
        for name in ("scope", "status", "is_flagged"):
            if name in filters:
                qs = qs.filter(**{name: filters[name]})
        if "date_from" in filters:
            qs = qs.filter(document_date__gte=filters["date_from"])
        if "date_to" in filters:
            qs = qs.filter(document_date__lte=filters["date_to"])

        # --- Pagination ---
        paginator = PageNumberPagination()
        paginator.page_size = 50
        page = paginator.paginate_queryset(qs, request)
        serializer = ActivityRowSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


# ===========================================================================
# PATCH /api/rows/{id}/approve/
# ===========================================================================

class ApproveRowView(APIView):
    """
    Approve and immediately lock a single ActivityRow.

    Transition: any non-LOCKED status → LOCKED
    AuditLog: before_value={'status': <old>}, after_value={'status': 'LOCKED'}
    Error 400: if row is already LOCKED or REJECTED
    """

    @transaction.atomic
    def patch(self, request: Request, pk: int) -> Response:
        row = _locked_rows(request).filter(pk=pk).first()
        if row is None:
            return Response(
                {"error": f"ActivityRow {pk} not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if row.status in (ActivityRow.STATUS_LOCKED, ActivityRow.STATUS_REJECTED):
            return Response(
                {"error": f"Row {pk} is already {row.status} and cannot be approved."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        _approve_and_lock(row, request.user.pk, row.client)

        row.refresh_from_db()
        return Response(ActivityRowSerializer(row).data, status=status.HTTP_200_OK)


# ===========================================================================
# PATCH /api/rows/{id}/reject/
# ===========================================================================

class RejectRowView(APIView):
    """
    Reject an ActivityRow with a mandatory reason.

    Body: { "reason": "<string>" }
    Error 400: if row is already LOCKED
    """

    @transaction.atomic
    def patch(self, request: Request, pk: int) -> Response:
        body = RejectBodySerializer(data=request.data)
        if not body.is_valid():
            return Response(body.errors, status=status.HTTP_400_BAD_REQUEST)

        row = _locked_rows(request).filter(pk=pk).first()
        if row is None:
            return Response(
                {"error": f"ActivityRow {pk} not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if row.status == ActivityRow.STATUS_LOCKED:
            return Response(
                {"error": f"Row {pk} is LOCKED and cannot be rejected."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        actor = request.user.pk
        ActivityRow.objects.filter(pk=pk).update(
            status=ActivityRow.STATUS_REJECTED,
            reviewed_by_id=actor,
            reviewed_at=_now(),
        )
        AuditLog.objects.create(
            client=row.client,
            activity_row=row,
            actor_id=actor,
            action=AuditLog.ACTION_REJECTED,
            detail=body.validated_data["reason"],
            before_value={"status": row.status},
            after_value={"status": ActivityRow.STATUS_REJECTED},
        )

        row.refresh_from_db()
        return Response(ActivityRowSerializer(row).data, status=status.HTTP_200_OK)


# ===========================================================================
# POST /api/rows/bulk-approve/
# ===========================================================================

class BulkApproveView(APIView):
    """
    Approve and lock a batch of ActivityRows in a single DB transaction.

    Body:    { "row_ids": [<int>, ...] }
    Response: { "approved": <int>, "skipped": <int> }

    Rows already LOCKED or REJECTED are silently skipped (counted in 'skipped').
    """

    def post(self, request: Request) -> Response:
        body = BulkApproveBodySerializer(data=request.data)
        if not body.is_valid():
            return Response(body.errors, status=status.HTTP_400_BAD_REQUEST)

        row_ids = body.validated_data["row_ids"]
        actor = request.user.pk
        approved = 0
        skipped = 0

        with transaction.atomic():
            rows = list(_locked_rows(request).filter(pk__in=row_ids))
            found_ids = {row.pk for row in rows}

            # Count IDs that weren't found, or belong to another client, as skipped
            skipped += len(set(row_ids) - found_ids)

            for row in rows:
                if row.status in (ActivityRow.STATUS_LOCKED, ActivityRow.STATUS_REJECTED):
                    skipped += 1
                    continue
                _approve_and_lock(row, actor, row.client)
                approved += 1

        return Response(
            {"approved": approved, "skipped": skipped},
            status=status.HTTP_200_OK,
        )


# ===========================================================================
# GET /api/summary/
# ===========================================================================

class SummaryView(APIView):
    """
    Aggregate summary for the client of the logged-in user.

    Response:
      {
        "total_rows": int,
        "pending_review": int,
        "flagged": int,
        "approved": int,
        "rejected": int,
        "total_kgco2e": float,
        "scope_breakdown": {"1": float, "2": float, "3": float}
      }
    """

    def get(self, request: Request) -> Response:
        qs = ActivityRow.objects.filter(client=client_of(request))

        # One query for all numbers. order_by() removes the default order, which the totals don't need.
        numbers = qs.order_by().aggregate(
            total_rows=Count("pk"),
            pending_review=Count("pk", filter=Q(status__in=[ActivityRow.STATUS_PENDING, ActivityRow.STATUS_REVIEWED])),
            flagged=Count("pk", filter=Q(is_flagged=True)),
            approved=Count("pk", filter=Q(status__in=[ActivityRow.STATUS_APPROVED, ActivityRow.STATUS_LOCKED])),
            rejected=Count("pk", filter=Q(status=ActivityRow.STATUS_REJECTED)),
            total_kgco2e=Sum("co2e_kg", default=0),
            **{f"scope_{scope}": Sum("co2e_kg", filter=Q(scope=scope), default=0) for scope in (1, 2, 3)},
        )
        data = {**numbers, "scope_breakdown": {str(scope): numbers[f"scope_{scope}"] for scope in (1, 2, 3)}}
        serializer = SummarySerializer(data)
        return Response(serializer.data, status=status.HTTP_200_OK)


# ===========================================================================
# GET /api/audit-log/
# ===========================================================================

class AuditLogView(APIView):
    """
    Return AuditLog entries, newest first.

    Query params:
      row_id — optional, filter by ActivityRow pk
    """

    def get(self, request: Request) -> Response:
        qs = AuditLog.objects.filter(client=client_of(request)).order_by("-timestamp")

        filters = _checked_filters(AuditLogFilterSerializer, request)
        if "row_id" in filters:
            qs = qs.filter(activity_row_id=filters["row_id"])

        paginator = PageNumberPagination()
        paginator.page_size = 100
        page = paginator.paginate_queryset(qs, request)
        serializer = AuditLogSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)
