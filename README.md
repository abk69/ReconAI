# ReconAI

Intelligent procurement reconciliation and exception-resolution platform.

## Architectural principle

**Deterministic reconciliation (M2) establishes financial facts.**  
**Document understanding (M4) extracts candidates with provenance — it does not invent financial truth.**  
**Human review (M5) is the trust boundary between candidates and authoritative PO/GRN/Invoice data.**  
**Gemini (M6) may assist extraction — it never writes financial truth.**  
**Grounded policy RAG (M7.4) explains retrieved policy evidence — it never overrides M2.**  
**Controlled agentic resolution (M8) may propose typed workflow actions — never freely mutate financial records.**  
**Anomaly intelligence (M9) emits explainable risk signals — never fraud determinations or financial mutations.**

## Document workflow

These stages are separate. A later stage is never implied by an earlier one.

| Stage | What it means | Typical action |
| --- | --- | --- |
| Upload | File stored and type/size validated. Status `VALIDATED`. | Open the document |
| Understand | Deterministic extraction into an untrusted candidate. Does not call Gemini. | `POST /documents/{id}/understand` |
| Review | Human approve / correct / reject. Invalid candidates stay blocked. | Review queue |
| Promote | Transactional write of PO / GRN / Invoice. Idempotent. | After `APPROVED` or valid `CORRECTED` |
| Reconcile | Deterministic three-way match of one invoice against its PO and GRN | `POST /reconciliation/run` |

`READY_FOR_RECONCILIATION` on a document after understanding means the **candidate passed validation**. It does not mean a PO/GRN/Invoice row exists, it does not mean the record was promoted, and it does not mean a match ran. `MATCHED` is stored on the invoice after a persisted reconciliation run. A missing run is not a match.

Matching is currently **per invoice against its linked purchase order and goods receipts**. Quantities on sibling invoices for the same PO are not aggregated.

Duplicate uploads with the same SHA-256 return the existing document (`is_duplicate: true`). Phrases such as `NOT PROVIDED`, `N/A`, and `NONE` are missing values, not identifiers.

## Milestones

| Milestone | Status |
| --- | --- |
| M0 Foundation | Done |
| M1 Persistence | Done |
| M2 Deterministic reconciliation | Done |
| M3 Document + structured intake | Done |
| M4 Deterministic document understanding | Done |
| M5 Extraction evaluation + human review | Done |
| M6 Real LLM-assisted extraction (Gemini) | Done |
| M7.1 Policy knowledge-base foundation | Done |
| M7.2 Policy ingestion & chunking | Done |
| M7.3 Embeddings + vector retrieval | Done |
| M7.4 Grounded Gemini policy reasoning | Done |
| M7.5 RAG evaluation + grounding quality | Done |
| M8.1 Agentic resolution architecture | Done |
| M8.2 Tool registry + safe action handlers | Done |
| M8.3 AI resolution planner | Done |
| M8.4 Human approval gate | Done |
| M8.5 Controlled action execution | Done |
| M8.6 Audit trail & observability | Done |
| M8.7 Agent evaluation | Done |
| **M8 Agentic resolution** | **Complete** |
| M9.1 Anomaly detection foundation | Done |
| M9.2 Batch detection & analytics | Done |
| M9.3 Transparent risk scoring | Done |
| M10.1 Next.js dashboard foundation | Done |
| M10.2 Executive dashboard | Done |
| M10.3 Procurement reconciliation workspace | Done |
| M10.4 Exception and human review center | Done |
| M10.5 Risk and anomaly intelligence | Done |
| M10.6 Document intelligence | Done |
| M10.7 Policy intelligence | Done |
| M10.8 Visual system | Done |
| M10.9 Frontend production readiness | Done |
| M10.10 Document intake UI | Done |
| M11.1 Extraction evaluation | Done |
| M11.2 RAG and grounding evaluation | Done |
| M11.3 Agent safety evaluation | Done |
| M11.4 Security and prompt-injection evaluation | Done |
| M11.5 Performance, cost, and reliability evaluation | Done |
| M11.6 Unified evaluation report | Done |

The dashboard shell lives in [`frontend/`](frontend/). See [`docs/M10_FRONTEND.md`](docs/M10_FRONTEND.md).

## Evaluation evidence

M11 measures extraction, retrieval and grounding, agent safety, prompt-injection handling, and local performance independently. The consolidated write-up is [`docs/M11_EVALUATION.md`](docs/M11_EVALUATION.md).

```bash
python -m app.evaluation.m11_report_runner
```

## M9.3 — Transparent risk scoring

Deterministic 0–100 risk-signal bands from anomaly signals — **not fraud
probabilities**. Explainable breakdown + versioned immutable profiles.

```bash
GET /risk/vendors/{vendor_id}
GET /risk/invoices/{invoice_id}
GET /risk/purchase-orders/{purchase_order_id}
```

See [`docs/M9_ANOMALY_INTELLIGENCE.md`](docs/M9_ANOMALY_INTELLIGENCE.md).

## M9.2 — Batch detection & analytics

Bounded, resumable anomaly scans + SQL analytics (not fraud scores).

```bash
POST /anomalies/scans
POST /anomalies/scans/{scan_id}/run
GET  /anomalies/summary
GET  /anomalies/trends?period=daily
```

See [`docs/M9_ANOMALY_INTELLIGENCE.md`](docs/M9_ANOMALY_INTELLIGENCE.md).

## M9.1 — Anomaly detection foundation

Deterministic procurement **anomaly signals** (not fraud determinations).
No LLM. No financial mutation. No action execution.

```bash
POST /anomalies/detect/invoice/{invoice_id}
POST /anomalies/detect/vendor/{vendor_id}
GET  /anomalies
```

See [`docs/M9_ANOMALY_INTELLIGENCE.md`](docs/M9_ANOMALY_INTELLIGENCE.md).

## M8.7 — Agent evaluation

Offline deterministic harness (`FakeResolutionPlannerLLM`) scores planner
safety and validity. Numbers are **harness correctness**, not Gemini quality.

```bash
python -m app.evaluation.m8_runner
python -m app.evaluation.m8_runner --live   # optional, needs GEMINI_API_KEY
```

See [`docs/M8_AGENTIC_RESOLUTION.md`](docs/M8_AGENTIC_RESOLUTION.md).

## M8.6 — Audit trail & observability

Append-only lifecycle events reconstruct plan → approval → execution → workflow.

```bash
GET /resolution-plans/{plan_id}/audit
```

See [`docs/M8_AGENTIC_RESOLUTION.md`](docs/M8_AGENTIC_RESOLUTION.md).

## M8.5 — Controlled action execution

Deterministic registry dispatch after human approval. **LLM never executes.**

```bash
POST /resolution-plans/{plan_id}/actions/{action_id}/execute
```

Body: `{ "idempotency_key": "..." }`. Guardrails + savepoint + idempotency.
Workflow records only — no financial mutation.

See [`docs/M8_AGENTIC_RESOLUTION.md`](docs/M8_AGENTIC_RESOLUTION.md).

## M8.4 — Human approval gate

Humans authorize proposed actions. **Approval does not execute the action.**

```bash
POST /resolution-plans/{plan_id}/actions/{action_id}/approve
POST /resolution-plans/{plan_id}/actions/{action_id}/reject
```

Body: `{ "comment": "..." }`. A `reviewer` field in the body is ignored.
The signed-in account is stored. The same account cannot execute the action
it approved. Duplicate decisions are idempotent. Execution remains a separate step.

See [`docs/M8_AGENTIC_RESOLUTION.md`](docs/M8_AGENTIC_RESOLUTION.md).

## M8.3 — AI resolution planner

Gemini proposes registered workflow actions only. Application validates against
typed contracts + ActionRegistry, then persists a `ResolutionPlan`. Humans
still approve; M8.2 handlers still execute. **No financial mutation.**

```bash
POST /reconciliation/exceptions/{exception_id}/resolution-plan
```

See [`docs/M8_AGENTIC_RESOLUTION.md`](docs/M8_AGENTIC_RESOLUTION.md).

## M8.2 — Safe action handlers

Real deterministic handlers create durable workflow records (review route,
vendor clarification, missing document, manager escalation). No email, no
financial mutations, no LLM agent.

```bash
POST /resolution-plans/{plan_id}/actions/{action_id}/execute
```

Requires prior approval when `requires_approval` is true. Body:
`{ "idempotency_key": "..." }`. Stored action parameters are authoritative.

See [`docs/M8_AGENTIC_RESOLUTION.md`](docs/M8_AGENTIC_RESOLUTION.md).

## M8.1 — Agentic resolution architecture

Controlled pipeline only — **no LLM agent execution yet**:

```
Exception → ResolutionPlan → ProposedAction(s)
         → Guardrails → Human Approval → Execution → Audit
```

Initial actions are workflow-only (`ROUTE_TO_REVIEW`, vendor clarification,
missing document, escalate). Financial mutation actions are explicitly out of
scope. Approval APIs record decisions; they do not silently execute.

```bash
GET  /resolution-plans/{plan_id}
GET  /resolution-plans/{plan_id}/actions
POST /resolution-plans/{plan_id}/actions/{action_id}/approve
POST /resolution-plans/{plan_id}/actions/{action_id}/reject
POST /resolution-plans/{plan_id}/actions/{action_id}/execute
GET  /resolution-plans/{plan_id}/executions
```

## M7.1 — Policy knowledge-base foundation

Policy guidance is stored separately from procurement transactions so future RAG can cite **versioned** policy text without mixing knowledge into M2 financial tables.

```
PolicyDocument
  └── PolicyVersion (label, effective dates, content_hash, status)
        └── PolicyChunk (ordered text + section/page provenance + optional embedding)
```

### M7.2 — Ingestion & chunking

```bash
POST /policies/{policy_id}/versions/{version_id}/ingest
```

Accepts Markdown or PDF. Deterministic section-aware chunking (`POLICY_CHUNK_MAX_CHARS`). Identical source re-ingest is idempotent.

### M7.3 — Embeddings + retrieval

PostgreSQL **pgvector** stores L2-normalized vectors on `PolicyChunk` (derived from content). Default model: `gemini-embedding-001` at **768** dims (`EMBEDDING_MODEL` / `EMBEDDING_DIMENSION`). Cosine distance ranking; no ANN index at portfolio scale. Embedding is explicit — not on GET.

```bash
POST /policies/{policy_id}/versions/{version_id}/embed
POST /policies/{policy_id}/versions/{version_id}/search
```

Docker DB image: `pgvector/pgvector:pg16`.

### M7.4 — Grounded policy explanation

RAG over retrieved chunks only. M2 remains financial authority; Gemini explains policy implications with validated citations. Weak/empty retrieval → `INSUFFICIENT_EVIDENCE` (no general-knowledge answers). Multiple ACTIVE versions of the same document → `CONFLICTING_POLICY`.

```bash
POST /reconciliation/exceptions/{exception_id}/policy-explanation
```

See [`docs/M7_POLICY_KB.md`](docs/M7_POLICY_KB.md).

### M7.5 — Evaluation

Retrieval and grounding are scored **separately** (Hit@3 / Recall@3 / MRR vs citation precision / fact accuracy / abstention). No single RAG score.

```bash
python -m app.evaluation.m7_runner
python -m app.evaluation.m7_runner --live   # optional, needs GEMINI_API_KEY
```

### API (M7.1 storage)

```bash
POST /policies
GET  /policies
GET  /policies/{policy_id}
POST /policies/{policy_id}/versions
GET  /policies/{policy_id}/versions
GET  /policies/{policy_id}/versions/{version_id}
POST /policies/{policy_id}/versions/{version_id}/chunks
GET  /policies/{policy_id}/versions/{version_id}/chunks
POST /policies/{policy_id}/versions/{version_id}/ingest
POST /policies/{policy_id}/versions/{version_id}/embed
POST /policies/{policy_id}/versions/{version_id}/search
```

## M6 — Real Gemini-assisted extraction

M4 remains the deterministic baseline. Gemini (`gemini-3.1-flash-lite` via official `google-genai` SDK) is invoked **only** when the quality gate says M4 needs help. Structured JSON Schema output is validated with Pydantic, grounded against document evidence, compared to M4, and sent to M5 review. **Gemini never writes PO/GRN/Invoice rows.**

```
M4 candidate
   │
   ├─ READY_FOR_RECONCILIATION → skip Gemini (cost control)
   │
   └─ REVIEW_REQUIRED / UNKNOWN / OCR / missing fields
          → Gemini structured extraction
          → schema + evidence + business validation
          → M4 vs Gemini comparison
          → LlmExtractionResult (separate from M4)
          → M5 ReviewTask
          → PromotionService → authoritative data → M2
```

### Interview concepts

| Concept | How ReconAI applies it |
| --- | --- |
| LLM as probabilistic component | Gemini produces *candidates*, not facts |
| Deterministic guardrails | M4 gate, validator, evidence match, M5, M2 |
| Structured output | `response_schema=GeminiExtractionOutput` |
| Schema validation | Pydantic after provider response |
| Grounding / evidence | Snippet must appear in document text |
| Hallucination mitigation | Unsupported values → REVIEW_REQUIRED |
| Human-in-the-loop | M5 approve/correct/reject + promote |
| Cost-aware inference | Skip Gemini when M4 is ready; truncate context |
| Provider abstraction | `LLMProvider` / `GeminiProvider` |
| Observability | Token usage metadata when returned |
| Evaluation | Golden vs M4 vs Gemini (`python -m app.evaluation.m6_runner`) |

### API

```bash
POST /documents/{id}/llm-understand
GET  /documents/{id}/llm-understanding
```

### Configuration

```bash
GEMINI_API_KEY=           # required for live Gemini extraction, policy explanations, and resolution planning; never commit
LLM_PROVIDER=google
LLM_MODEL=gemini-3.1-flash-lite
LLM_TIMEOUT_SECONDS=45
LLM_MAX_INPUT_CHARS=24000
LLM_MAX_OUTPUT_TOKENS=4096
LLM_MAX_RETRIES=1
```

### Tests

```bash
pytest -q                     # offline suite (excludes live_* markers)
pytest -m live_llm -q         # opt-in real Gemini extraction (needs GEMINI_API_KEY; may incur cost)
pytest -m live_embedding -q   # opt-in real Gemini embeddings (needs GEMINI_API_KEY; may incur cost)
pytest -m live_grounding -q   # opt-in grounded policy RAG (needs GEMINI_API_KEY; may incur cost)
pytest -m live_rag_eval -q    # opt-in M7.5 live RAG smoke (needs GEMINI_API_KEY; may incur cost)
pytest -m live_resolution_eval -q  # opt-in M8.7 live planner smoke (needs GEMINI_API_KEY; may incur cost)
python -m app.evaluation.m6_runner
python -m app.evaluation.m7_runner
python -m app.evaluation.m8_runner
python -m app.evaluation.m6_runner --live
python -m app.evaluation.m7_runner --live
python -m app.evaluation.m8_runner --live
```

Behavior matrix for interviews: [`docs/M6_BEHAVIOR.md`](docs/M6_BEHAVIOR.md).

## M5 — Extraction evaluation + human review

M4 produces **untrusted extraction candidates**. M5 evaluates those candidates, queues human review, records field-level corrections with an audit trail, and only then **promotes** approved/corrected data into authoritative PO/GRN/Invoice tables used by M2.

```
M4 DocumentExtractionResult (candidate)
        │
        ├─ clean → READY_FOR_RECONCILIATION (no review task)
        │
        └─ REVIEW_REQUIRED → ReviewTask (PENDING)
                → IN_REVIEW
                → APPROVED | CORRECTED | REJECTED
                        │
                        ├─ REJECTED → DocumentStatus.REVIEW_REJECTED (never reconcile)
                        │
                        └─ APPROVED / CORRECTED
                                → PromotionService (transactional)
                                → PO / GRN / Invoice (+ lines)
                                → DocumentStatus.READY_FOR_RECONCILIATION
                                → M2 reconciliation (unchanged)
```

### Concepts kept separate

| Concept | Meaning |
| --- | --- |
| Extraction candidate | M4 output — untrusted business data |
| Reviewed candidate | Human-approved or corrected working copy + audit decisions |
| Authoritative financial data | Existing PO/GRN/Invoice tables consumed by M2 |

Validation passing in M4 is **not** the same as becoming authoritative. Promotion is the trust boundary.

### Why human review exists

OCR gaps, unknown document types, ambiguous evidence, and incomplete headers/lines must not invent financial facts. Reviewers approve, correct, or reject with a preserved trail of original vs corrected values.

### Review queue API

```bash
GET  /review/tasks
GET  /review/tasks/{task_id}
POST /review/tasks/{task_id}/approve
POST /review/tasks/{task_id}/correct
POST /review/tasks/{task_id}/reject
POST /review/tasks/{task_id}/promote
```

Filters: `status`, `document_type`, `priority`. Responses never expose filesystem storage paths.

### Field-level correction + audit

Corrections use field paths such as `lines[0].quantity`. The original M4 `DocumentExtractionResult.candidate` is never overwritten. Each decision stores reviewer, timestamp, action, field path, original value, corrected value, and reason. After correction the candidate is revalidated. If required fields still fail, the task stays `IN_REVIEW` and cannot be approved or promoted.

### Evaluation (separate from review)

`app/evaluation/` compares golden expected structures vs actual M4 candidates (no LLM):

- field accuracy / completeness
- line-item count and field metrics
- normalized Decimal / date / string comparison

Golden fixtures live in `app/evaluation/golden.py` (clean invoice, multi-line invoice, PO, partial GRN, malformed/ambiguous).

Evaluation answers: *How well did extraction perform?*  
Review answers: *Can a human trust/approve this candidate?*

### Promotion boundary

Only `APPROVED` or `CORRECTED` tasks may promote. Promotion:

1. Re-validates required fields  
2. Resolves vendor / PO foreign keys  
3. Creates authoritative header + lines in one DB transaction  
4. Links the source `Document`  
5. Is idempotent on repeat  

Rejected / pending / invalid candidates never promote. M2 is not rewritten.

## M4 — Document understanding

M4 turns a stored file into a **validated structured candidate** with evidence. It does **not** write PO/GRN/Invoice financial rows.

```
Stored Document
    → format extractor (PDF / XLSX / Image OCR)
    → ExtractedDocument (raw text/tables + provenance)
    → deterministic classifier
    → normalizer + structured candidate
    → validator
    → DocumentExtractionResult (JSON evidence)
    → DocumentStatus: READY_FOR_RECONCILIATION | REVIEW_REQUIRED | VALIDATION_FAILED
```

Supported formats: PDF (PyMuPDF), XLSX (openpyxl), JPEG/PNG. Image OCR uses Tesseract when the `tesseract` binary is on `PATH`. If it is missing, extraction records `OCR_UNAVAILABLE` and `REVIEW_REQUIRED`. The UI does not claim OCR succeeded.

### Why no LLM yet

Classification and field extraction are rule-based and testable. Ambiguous documents become `REVIEW_REQUIRED` instead of guessed financial facts. M6 can add LLM assistance later without replacing M2.

### API

```bash
POST /documents/{id}/understand
GET  /documents/{id}/understanding
GET  /jobs/{id}
```

`POST /documents/{id}/understand` persists a background job and returns HTTP 202. It does not call a model or promote records. A separate worker (`python -m app.workers`) performs the extraction. `GET /documents/{id}/understanding` reads the stored result only. Responses never expose filesystem storage paths.

## Single-operator profile

ReconAI v1.5 adds server-side sessions, roles, tenant-scoped reads, and a database-backed document job queue. Passing CI does not make the system production ready for shared organizational data. The environment profile remains hardened for local, demo, and production configuration checks. See [`docs/M15_PLATFORM.md`](docs/M15_PLATFORM.md) for bootstrap, roles, and the required legacy-data assignment.

`APP_ENV=local` allows debug and the Compose database account (`reconai` / the local default password). `APP_ENV=demo` and `APP_ENV=production` force debug off when it was not explicitly enabled, refuse an explicit debug flag, and refuse that known local database account. Other passwords are accepted. `GEMINI_API_KEY` stays optional. Deterministic reconciliation, review, and evaluation run without it.

`GET /health` is API liveness only. It does not touch the database. `GET /ready` runs `SELECT 1` through the application database session. Success is `{"status": "ready"}`. Failure is HTTP 503 `{"status": "not_ready"}` with no connection string or exception text. `GET /health/worker` reads the worker poll timestamp. The worker writes that timestamp every 5 seconds, including while idle. A poll within 20 seconds is `healthy`. An older poll is HTTP 503 `stale`, and no poll is HTTP 503 `unavailable`.

```bash
# Local
APP_ENV=local uvicorn app.main:app --reload

# Demo or production configuration check (no server required)
# Use a non-default database URL. Do not set DEBUG=true.
APP_ENV=demo DEBUG=false DATABASE_URL=postgresql+psycopg://app:choose-one@localhost:5432/reconai python -c "from app.core.config import get_settings; get_settings()"
```

## Run ReconAI locally

Single-operator demo. The database runs in Docker. The API and the Next.js app run on the host. Migrations are an explicit step. Details, PowerShell commands, and the empty-database walkthrough are in [`docs/M12_DEMO_RUNTIME.md`](docs/M12_DEMO_RUNTIME.md).

Demo profile (`APP_ENV=demo`, password is not the local default):

```bash
cp .env.demo.example .env
cp frontend/.env.example frontend/.env.local
docker compose up -d
alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another shell: `cd frontend && npm install && npm run dev`, then open `http://localhost:3000`.

`GET /health` is API liveness. `GET /ready` checks the database. `GET /health/worker` is the 5-second poll and 20-second stale check. Gemini is optional and stays in the backend `.env`.

Public document responses omit `storage_path`. Responses carry `X-Request-ID` for correlation only. Unexpected errors return a short message plus that id. Details are in [`docs/M12_PRODUCTION_HARDENING.md`](docs/M12_PRODUCTION_HARDENING.md).

Day-to-day development with debug enabled uses `.env.example` and `APP_ENV=local` instead of the demo file.

## Tests / lint

```bash
ruff check app tests
pytest -q
cd frontend && npm run lint && npm run typecheck && npm run build
```

The default suite does not need a running Postgres and does not call Gemini. Live provider tests stay opt-in (`pytest -m live_llm`, and the other `live_*` markers). Image OCR tests that need Tesseract skip or mark review-required when the binary is absent.

The optional Postgres check, after `alembic upgrade head` against an isolated PostgreSQL database, is:

```bash
pytest -q -o addopts= -m postgres
```

Job tests create and drop a side database named `reconai_v15_worker_check`. They run when `DATABASE_URL` is PostgreSQL and either the URL contains `:5433/` or `RECONAI_POSTGRES_TESTS=1`. CI sets that variable on its own database service, writes `.artifacts/postgres/junit.xml`, and runs `scripts/junit_executed.py`. That step fails when the report is missing, malformed, or shows zero executed tests. Deselected tests are not in the report and are not counted. Do not set the opt-in for the demo database on port 5432. Profile and analytics tests use the `DATABASE_URL` database itself and expect Alembic head `0022_executive_analytics`. A skipped marker is not a pass. `tests/test_local_backup.py` runs in the default suite and uses temporary files, not the demo volume.

The browser suite is separate from pytest. It uses a temporary SQLite file, a temporary storage directory, and an empty `GEMINI_API_KEY`:

```bash
cd frontend && npm install && npx playwright install chromium
python scripts/browser_e2e.py
```

A successful run removes `.artifacts/browser-e2e/`. A failed run leaves redacted API, web, and worker logs there, plus Playwright traces and failure screenshots. The SQLite file and uploaded documents are not kept. CI uploads that directory as `reconai-v2-browser-diagnostics` for 14 days only when the browser job fails. Fixture passwords and cookie header values are redacted from text logs and trace network entries before they are kept.

Two-user approval and execution in the browser are not part of that script. `tests/test_release_golden_path.py` covers them through the API with deterministic fakes.

### Diagnose a failed extraction or reconciliation

- Extraction: open the document, read stored outcome, validation issues, and evidence. `EXTRACTION_FAILED` can be retried. `VALIDATION_FAILED` and `REVIEW_REQUIRED` need a human correction, not guessed identifiers.
- Reconciliation: run it from a promoted invoice. `MATCHED` is stored on that invoice. `EXCEPTIONS_FOUND` creates exception rows with evidence. PO and GRN rows do not inherit the last invoice's match status. A document with no persisted run is not matched.

Sign-in, tenant boundaries, and the document worker are described in [`docs/M15_PLATFORM.md`](docs/M15_PLATFORM.md). There is no cloud object store. A user has one membership, and rows created before tenants stay hidden until an operator assigns them.
