# M12.2 Demo runtime

This is a local demo with secure local accounts, one tenant per signed-in user, and a separate worker process. This guide starts the processes from a checkout. It is not a production hardening guide and it does not publish a release. Shared organizational deployment still needs the controls in [`M15_PLATFORM.md`](M15_PLATFORM.md) and [`M12_PRODUCTION_HARDENING.md`](M12_PRODUCTION_HARDENING.md).

## Architecture

```text
PostgreSQL + pgvector   (Docker Compose)
        |
FastAPI                 (host, app.main:app)
        |
Next.js                 (host, frontend/)
```

The database container does not run migrations. `alembic upgrade head` is a separate step. Gemini is optional. The frontend never receives `GEMINI_API_KEY`.

## Prerequisites

- Python 3.11+
- Node.js 22
- Docker, for the database only
- A virtual environment with `pip install -r requirements.txt`

## Environment setup

Backend settings live in the repository root. Frontend settings live in `frontend/`. Names match `app/core/config.py` and `frontend/lib/config/env.ts`.

| Variable | Where | Role |
| --- | --- | --- |
| `APP_ENV` | backend | `local`, `demo`, or `production` |
| `DEBUG` | backend | Allowed for `local`. Refused when set true for `demo` or `production` |
| `DATABASE_URL` | backend | SQLAlchemy URL, `postgresql+psycopg://...` |
| `POSTGRES_USER` | Compose | Database role. Must match `DATABASE_URL` |
| `POSTGRES_PASSWORD` | Compose | Database password. Must match `DATABASE_URL` |
| `POSTGRES_DB` | Compose | Database name |
| `GEMINI_API_KEY` | backend | Optional. Empty is valid |
| `CORS_ORIGINS` | backend | Browser origin, default `http://localhost:3000` |
| `STORAGE_ROOT` | backend | Local directory for uploaded files. Default `storage/documents` |
| `NEXT_PUBLIC_API_BASE_URL` | frontend | API origin, default `http://localhost:8000` |

`local` may use the Compose fallback account. `demo` and `production` refuse that account and refuse `DEBUG=true`.

PowerShell, demo profile:

```powershell
Copy-Item .env.demo.example .env
Copy-Item frontend\.env.example frontend\.env.local
```

bash:

```bash
cp .env.demo.example .env
cp frontend/.env.example frontend/.env.local
```

`frontend/.env.local` is optional. The UI already defaults to `http://localhost:8000`.

For day-to-day development with debug enabled, copy `.env.example` instead. That file is `APP_ENV=local`.

## Database startup

PowerShell or bash, from the repository root:

```bash
docker compose up -d
```

Compose starts `pgvector/pgvector:pg16` only. The published port is 5432. The volume name is `reconai_pgdata`.

Set `POSTGRES_PASSWORD` before the first start of a new volume. Postgres keeps the password it was initialized with. Changing `.env` later does not change an existing volume. `docker compose down -v` deletes that data.

## Migration

```bash
alembic upgrade head
```

Windows, when the virtualenv is `.venv`:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

The current head is `0022_executive_analytics`. The application does not migrate itself on startup. Existing rows are not assigned to a tenant by the migration. Historical actor columns stay empty. Existing reconciliation exceptions keep a null financial impact until that invoice is reconciled again. See [`M15_PLATFORM.md`](M15_PLATFORM.md) and [`M10_FRONTEND.md`](M10_FRONTEND.md) before serving the API to more than one person.

## Backend startup

Demo profile, after `.env` is the demo example:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

bash:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The entrypoint is `app.main:app`. Binding to `127.0.0.1` keeps the demo on this machine. Gemini is not required for the process to start.

## Frontend startup

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`. The dashboard calls `NEXT_PUBLIC_API_BASE_URL`.

## Worker startup

Start the worker after migrations and before uploading documents that should be understood:

```powershell
.\.venv\Scripts\python.exe -m app.workers
```

bash:

```bash
python -m app.workers
```

The API can start without the worker. Jobs stay queued until a worker claims them. The worker claims with `FOR UPDATE SKIP LOCKED` on PostgreSQL. A stopped worker is `stale` on `GET /health/worker` once its last poll is older than 20 seconds, and `unavailable` when it has never polled.

## Accounts and separation of duties

There is no SSO and no default administrator password. The first account is created with the bootstrap flow in [`M15_PLATFORM.md`](M15_PLATFORM.md). An administrator then creates other accounts in the same tenant with `POST /auth/users`. That request cannot choose a different tenant. `POST /auth/users/{id}/deactivate` turns an account off, revokes its sessions, and records an audit event. A person cannot deactivate their own account. Deactivated accounts cannot sign in.

Consequential action approval and execution must be two different signed-in users, including when both are administrators. One person cannot approve an action and then execute it. A local demo that needs to finish that flow needs a second account. The body field `reviewer` is ignored. The server stores the signed-in user.

Manual invoice entry (`POST /invoices`) is a human write. It is not document extraction and it is not promotion of a reviewed candidate. Promoted invoices are marked `promotion`. Older invoices can have no origin recorded.

A request without a tenant fails closed for tenant-owned reads and writes. Login, worker job claiming, and the legacy tenant-assignment command are the narrow exceptions, and the worker binds the job's tenant before business processing.

## Local backup and restore

Keep files on the local `STORAGE_ROOT`. Do not switch this demo to object storage. Quiesce the API and worker before a backup so new uploads and job writes are not split across the dump and the file copy. The script does not print database passwords.

```powershell
.\.venv\Scripts\python.exe scripts\local_backup.py backup --destination backups\2026-10-28T120000Z
```

The destination must be a new directory. It receives `database.dump`, `files\`, and `manifest.json` with SHA-256 checksums. Leave enough free disk for the database custom dump plus a full copy of `STORAGE_ROOT`. Keep backups off the machine that runs the demo, restrict who can read them, and delete old copies on a schedule you choose. The script does not delete old backups.

Restore files into an empty directory and compare them with the manifest before pointing a test API at them:

```powershell
.\.venv\Scripts\python.exe scripts\local_backup.py restore-files --destination backups\2026-10-28T120000Z --storage-root D:\reconai-restore\storage
```

Restore the database only into a different database name. The command refuses when `--target-database` is the database already named by `DATABASE_URL`.

```powershell
$env:DATABASE_URL = "postgresql+psycopg://reconai:password@localhost:5432/reconai"
.\.venv\Scripts\python.exe scripts\local_backup.py restore-database --destination backups\2026-10-28T120000Z --target-database reconai_restore_check
```

Then point a temporary `DATABASE_URL` at `reconai_restore_check` and a temporary `STORAGE_ROOT` at the restored files. Check:

```sql
SELECT COUNT(*) AS invoices FROM invoices;
SELECT COUNT(*) AS documents FROM documents;
SELECT entry_origin, COUNT(*) FROM invoices GROUP BY entry_origin;
```

Open a restored invoice only after its stored file checksum matches `manifest.json`. Do not run this restore against the demo database. `docker compose down -v` deletes the `reconai_pgdata` volume and is not a cleanup command.

Downgrade of `0021_foundation_readiness` is refused, without deleting rows, when two tenants already share a fingerprint or an idempotency key. Do not downgrade a database that has been used after this migration unless you have a backup and have checked that refusal.

Downgrade of `0022_executive_analytics` drops `financial_impact_amount`, `financial_impact_currency`, and `ix_invoices_invoice_date`. It does not delete exception rows. It does discard any impact values calculated after the upgrade, so do not downgrade a database whose impacts must be kept.

## Gemini

Leave `GEMINI_API_KEY` empty to use reconciliation, review, documents, anomalies, and the offline evaluation runners. Gemini-backed policy explanations and resolution planning require `GEMINI_API_KEY`. Live Gemini tests and live extraction may incur provider cost. Set the key in the backend `.env` only when you want live extraction, grounding, or planning. Do not put the key in `frontend/.env.local` or in a `NEXT_PUBLIC_` variable.

## Health and readiness

| Endpoint | Meaning |
| --- | --- |
| `GET /health` | API process is up. Does not touch the database. `{"status":"ok","service":"reconai"}` |
| `GET /ready` | Database answered `SELECT 1`. `{"status":"ready"}` or HTTP 503 `{"status":"not_ready"}` |
| `GET /health/worker` | Newest worker poll. The worker writes a timestamp every 5 seconds, including while idle. `healthy` means that poll is within 20 seconds. Older is HTTP 503 `stale`. No poll is HTTP 503 `unavailable`. |
| `GET /dashboard/summary` | Read-only counts. Empty after a fresh migration |

PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/ready
Invoke-RestMethod http://127.0.0.1:8000/dashboard/summary
```

bash:

```bash
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/ready
curl -s http://127.0.0.1:8000/dashboard/summary
```

Stop the API and `GET /health` fails. That is the API unavailable check. Start it again and both health and readiness should succeed after migrations. A worker that has never polled leaves `GET /health/worker` at `unavailable`. A worker that stops polling becomes `stale` after 20 seconds and is not reported as healthy.

## Demo workflow

There is no seed loader. Data you type into the UI is yours. The repository's scripted cases are synthetic and are not loaded into Postgres by the demo start.

After the dashboard opens:

1. Confirm the summary loads. An empty database says that no documents or exceptions are recorded.
2. Upload a file you created. Allowed types are PDF, JPEG, PNG, and XLSX, up to 10 MB. Upload only stores the file. A duplicate file opens the existing document.
3. Open the document and choose Understand document. That calls deterministic extraction and does not call Gemini. The page shows the stored outcome, detected type, and validation issues.
4. If the outcome needs review, open the review task. If the extraction is clean, choose Request review. Approve or correct it, then promote it. Promotion writes the authoritative purchase order, goods receipt, or invoice.
5. From a promoted invoice, confirm Run reconciliation. The status and any exceptions come from that response. Open an exception to see its stored evidence. A clean match has status `MATCHED` and no exception row. A document that has not been reconciled is not shown as matched.
6. JPEG/PNG understanding needs the Tesseract binary on `PATH`. Without it, the stored outcome is review-required with `OCR_UNAVAILABLE`. PDF and XLSX do not need Tesseract.
7. Read the evaluation evidence in `docs/M11_EVALUATION.md`, or regenerate the offline report:

```bash
python -m app.evaluation.m11_report_runner
```

That runner does not call Gemini and does not fill the demo database.

## Shutdown

Stop the API and `npm run dev` with Ctrl+C.

```bash
docker compose down
```

Add `-v` only when you intend to delete the database volume.

## Troubleshooting

- Startup says the default local database credentials cannot be used: `.env` still has the `reconai` / local-default password while `APP_ENV=demo`. Use `.env.demo.example` on a new volume.
- Startup says debug cannot be enabled: `APP_ENV` is `demo` or `production` and `DEBUG=true`. Set `DEBUG=false`.
- `/ready` is 503: Postgres is down, `DATABASE_URL` does not match the Compose account, or the password in the volume is the one from the first initialization.
- Password authentication failed after an edit to `POSTGRES_PASSWORD`: recreate the volume with `docker compose down -v`, then `docker compose up -d` and `alembic upgrade head`.
- The UI cannot reach the API: API is on port 8000, `NEXT_PUBLIC_API_BASE_URL` is `http://localhost:8000`, and `CORS_ORIGINS` includes `http://localhost:3000`. Restart `npm run dev` after changing `frontend/.env.local`.
- Port 5432 is already in use: stop the other Postgres or do not start a second Compose project.
- Understanding fails: the stored outcome, validation issues, and evidence are on the document page. Retry understanding after `EXTRACTION_FAILED`. Correct fields in review after `VALIDATION_FAILED`.
- Reconciliation is incomplete: promote the linked purchase order and goods receipt first. A price or quantity mismatch stores an exception; it is not a match.

## Security notes

- No Gemini key is committed. `.env` and `frontend/.env.local` stay untracked.
- Compose falls back to the local development account only when `POSTGRES_PASSWORD` is unset. The demo example uses a different password.
- `APP_ENV=demo` forces debug off.
- Uploads stay on the local disk under `STORAGE_ROOT`, with the existing type and size checks.
- Sign-in uses local accounts. Do not expose the API beyond this machine unless you have reviewed [`M15_PLATFORM.md`](M15_PLATFORM.md).

## Portfolio limitations

This is a single-machine demo. Accounts are local, files stay on disk, and there is no SSO or object storage. CI passing does not mean the system is ready for real procurement data. Evaluation numbers in `docs/M11_EVALUATION.md` are synthetic. Completing approval and execution takes two distinct users.

## Clean-checkout checklist

1. Clone the repository.
2. `python -m venv .venv` and `pip install -r requirements.txt`.
3. Copy `.env.demo.example` to `.env`.
4. Copy `frontend/.env.example` to `frontend/.env.local`.
5. `docker compose up -d`.
6. `alembic upgrade head`.
7. `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`.
8. `python -m app.workers` in a second terminal.
9. `GET /health` returns ok. `GET /ready` returns ready. `GET /health/worker` returns healthy within 20 seconds of the worker polling.
10. `cd frontend && npm install && npm run dev`.
11. Open `http://localhost:3000` and load the dashboard.
12. Stop Uvicorn and confirm `/health` no longer answers, then start it again.
