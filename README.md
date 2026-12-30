# Breathe ESG Ingestor

[![CI](https://github.com/itzrahuldas/breathe-esg-ingestor/actions/workflows/ci.yml/badge.svg)](https://github.com/itzrahuldas/breathe-esg-ingestor/actions/workflows/ci.yml)

Turns CSV files from SAP, electricity bills and travel bookings into CO₂e records that a person reviews. Every number can be traced back to the original row and to an official emission factor.

A prototype with a Django REST API, PostgreSQL and a React frontend. The data in it is made up.

**Live demo:** [breathe-esg-ingestor.vercel.app](https://breathe-esg-ingestor.vercel.app). Choose "Look around with the demo account". It is read-only and needs no password. The free server sleeps when nobody uses it, so the first page can take up to a minute.

![Architecture](Architecture%20Diagram.png)

## What it does

1. **Reads three kinds of files.** SAP exports with their technical column names, in several date formats and units; electricity bills, which it splits by month; and flights, hotels, taxis and trains.
2. **Estimates emissions** with 21 factors: 20 from the UK government's 2023 sheet and one for the Indian power grid. Each row links to the factor it used.
3. **Flags what looks wrong** instead of guessing: unknown plants and fuels, negative quantities, estimated meter readings, unreadable dates, cities without a hotel factor.
4. **Lets a person approve or reject.** Approved rows are locked, also when two people review at the same moment. Every step goes into a log that the app never changes.

## Who may see what

- Everything needs a token, except the two login addresses and a health check that says only "ok". Tokens end after 10 hours, and the server stores only a hash of them.
- Each user belongs to one client. The client always comes from the login. Asking for the data of another client is an error, and rows of other clients can't be seen or reviewed.
- The demo account can look at everything of its client and change nothing.

The rules are in [`access.py`](backend/ingestor/access.py), and [`test_access.py`](backend/tests/test_access.py) tries to get around them.

## Emission factors

All factors are in [`factors.py`](backend/ingestor/factors.py), each with its row in the official sheet. This command downloads the sheet and compares them:

```
cd backend
python scripts/check_factors.py
```

[`docs/SOURCES.md`](docs/SOURCES.md#emission-factors) lists every value with its source.

## Response times

Median with 10,000 stored rows on PostgreSQL 16, measured on a laptop with `scripts/measure_response_times.py`. The web server and the network are not included.

| Request | Database queries | Median | 95% are faster than |
|---|---:|---:|---:|
| `GET /api/summary/` | 5 | 18 ms | 24 ms |
| `GET /api/rows/` (50 rows) | 6 | 54 ms | 69 ms |
| `GET /api/rows/?status=FLAGGED` | 6 | 34 ms | 42 ms |
| `GET /api/audit-log/` (100 entries) | 6 | 22 ms | 27 ms |
| `POST /api/upload/` (500 SAP rows) | 2,009 | 3,060 ms | 3,092 ms |

The upload is slow because it writes every row, its original and its log entry one by one.

Every request is logged with method, path, status, time and user:

```
GET /api/rows/ 200 47.3 ms user=2
```

## Run it

You need Python 3.11 or newer and Node 24.

**Backend**

```
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py load_sample_data
python manage.py changepassword analyst
python manage.py runserver
```

On macOS or Linux, activate with `source .venv/bin/activate`. `changepassword` asks for a password for the user `analyst`, who may upload and approve. Without it you can still use the demo account.

**Frontend**, in a second terminal

```
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. To try an upload, use the files in `backend/ingestor/fixtures`.

**Tests**

```
cd backend
pytest
```

CI runs the tests on SQLite and PostgreSQL, and also checks and builds the frontend.

## API

| Method | Address | Purpose |
|---|---|---|
| `POST` | `/api/login/` | Username and password → token |
| `POST` | `/api/demo-login/` | Token for the read-only demo account |
| `POST` | `/api/logout/` | End this token |
| `GET` | `/api/me/` | Current user, client and rights |
| `POST` | `/api/upload/` | Upload a CSV file (`SAP`, `UTILITY` or `TRAVEL`) |
| `GET` | `/api/rows/` | Rows, 50 per page, with filters |
| `PATCH` | `/api/rows/{id}/approve/` | Approve and lock a row |
| `PATCH` | `/api/rows/{id}/reject/` | Reject a row, with a reason |
| `POST` | `/api/rows/bulk-approve/` | Approve up to 1,000 rows |
| `GET` | `/api/summary/` | Totals per status and scope |
| `GET` | `/api/audit-log/` | All events, newest first |

Send the token as `Authorization: Token <token>`.

## Deploy

`render.yaml` describes the backend and the database for [Render](https://render.com). The start command creates the tables and the demo data. The frontend is on Vercel.

| Setting | Where | Value |
|---|---|---|
| `DATABASE_URL` | backend | PostgreSQL address |
| `DJANGO_SECRET_KEY` | backend | any long random text |
| `CORS_ALLOWED_ORIGINS` | backend | address of the frontend |
| `ANALYST_PASSWORD` | backend | password of the user `analyst`, set again at every start; if it was never set, only the demo login works |
| `VITE_API_BASE_URL` | frontend | address of the backend |

To load the demo data again, run `python manage.py seed_mock_data --reset`. It replaces the demo client's data. Its users and all other clients stay.

## Limits

- All factors are from 2023, also for later activities. A real report uses the factors of each year.
- Natural gas and electricity from SAP files get no estimate yet, and every electricity bill uses the Indian grid factor.
- Flights work for ten airports, hotels for eleven cities.
- Files are read during the request, so very large files would time out.
- The totals include rejected rows. When a bill covers several months, each month except the last gets one day too few.
- There is no screen to manage users, and no single sign-on.

More in the docs: [data model](docs/MODEL.md), [decisions](docs/DECISIONS.md), [trade-offs](docs/TRADEOFFS.md), [sources](docs/SOURCES.md).
