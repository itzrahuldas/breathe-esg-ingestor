# Tradeoffs — Deliberate Cuts

This file documents things the codebase is **aware of but deliberately did not build**,
with the reasoning behind each decision. It is not a bug list — it is a record of
engineering judgment calls.

---

## 1. Two roles only, and no user management

**What was built:**
Login with expiring tokens, one client per user, and two kinds of access: may change data, or
read-only. Visitors use the read-only demo account.

**What was not built:**
An admin role with a screen to add users, clients and plant codes, users who belong to several
clients, single sign-on, and a second sign-off for approvals.

**Why not:**
Who may approve what, and whether an approval needs a second person, is a business decision that
belongs to the PM. Accounts can be created with `python manage.py shell` until then.

**What I would build next:**
Single sign-on with the client's identity provider. Only the login changes then: the permission
class and the client filter already work with any logged-in user.

---

## 2. Emission factors of one year only

**What was built:**
All factors are in one place, `ingestor/factors.py`, with the row of the official sheet they come
from. Every estimated `ActivityRow` points to its `EmissionFactor` record and so to the source.

**What was not built:**
Choosing the factor by activity date, and overrides per client. Only the 2023 factors are stored.

**What I would build next:**
Load the sheets of the other years and pick the factor whose `effective_from` and `effective_to`
contain the activity date.

---

## 3. No PDF bill parsing

**What it would be:**
OCR pipeline for utility PDF bills using `pdfplumber` or AWS Textract, with layout
detection to extract meter ID, consumption, and billing period.

**Why not built:**
OCR is fragile — it breaks when a utility redesigns their bill template. Every utility
has a different PDF layout. Portal CSV is available for all major utilities and produces
cleaner, more reliable data. Approximately 15% of utility clients only have PDF access.

**What I would build next:**
Only after mapping which specific clients need it, and only for utilities that genuinely
have no portal CSV option.

---

## 4. Analyst edit endpoint not built

**What it would be:**
`PATCH /api/rows/{id}/` allowing an analyst to correct `quantity`, `unit`, `scope`, or
`category` before approval.

**Why not built:**
The data model fully supports it — `ActivityRow` has `is_edited`, `edited_at`,
`edited_by_id`, `original_snapshot`, and `emission_factor_ref`. `AuditLog` has
`ACTION_EDITED` defined. The infrastructure is complete.

Editing adds significant validation complexity: should editing a `FLAGGED` row
auto-clear the flag? Should editing `scope` re-run the emission calculation? These
are product decisions that belong to the PM.

**What I would build next:**
`PATCH` endpoint with before/after `AuditLog` entry (`ACTION_EDITED`), automatic
`co2e_kg` recalculation using `EmissionFactor` lookup, and a UI diff view showing
original vs edited values.

---

## 5. Sequential integer PKs instead of UUIDs

**What the problem is:**
All models use Django's `BigAutoField`. Sequential IDs are enumerable — a caller
can iterate `/api/rows/1/`, `/api/rows/2/`, etc.

**Why not changed:**
Migrating PKs to `UUIDField` on an existing schema with multiple FK relationships
requires a coordinated migration across five tables. The correct fix is to apply
UUIDs from the start in a production schema.

**What I would build next:**
`UUIDField(primary_key=True, default=uuid.uuid4, editable=False)` on all models
from day one of a production schema design.

---

## 6. Hardcoded airport coordinates (10 airports)

**What the problem is:**
The travel parser computes flight distances using great-circle haversine against a
hardcoded dict of exactly 10 IATA codes: `BOM, DEL, LHR, BLR, MAA, HYD, CCU,
DXB, SIN, JFK`. Any booking with an unknown origin or destination is flagged.

**Why accepted:**
For the prototype, 10 airports cover the demo dataset. The flagging mechanism ensures
unknown airports are surfaced for human review rather than silently producing a wrong
distance.

**What I would build next:**
Seed `AIRPORT_COORDS` from the OurAirports public domain database (~57 kB CSV).
No API dependency — one-time static data load at startup.
