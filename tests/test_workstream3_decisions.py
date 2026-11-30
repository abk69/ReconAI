"""Workstream 3: AI, policy, and risk mutations stay off read requests."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_principal
from app.core.config import get_settings
from app.db.models import (
    AnomalyScanJob,
    LlmExtractionResult,
    PolicyGroundingResult,
    ProcessingJob,
    ReconciliationException,
    RiskProfileRecord,
    Tenant,
    Vendor,
)
from app.domain.enums import (
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    JobStatus,
    JobType,
    MembershipRole,
)
from app.embeddings.constants import DEFAULT_EMBEDDING_DIMENSION
from app.embeddings.fake import FakeEmbeddingProvider
from app.identity.service import AuthService, Principal
from app.llm.grounding_schemas import PolicyGroundingStatus
from app.main import app
from app.services.document_service import DocumentService
from app.services.policy_embedding_service import PolicyEmbeddingService
from app.storage.local import LocalFileStorage
from tests.conftest import TEST_TENANT_ID

PDF = b"%PDF-1.4 workstream-3"
POLICY = """# Price Variance Policy

## 1. Purpose

Pay the purchase order unit price.

## 2. Rule

A billed price above the purchase order price is a variance.
"""
_PASSWORD = "correct-horse-1"


@pytest.fixture
def api_client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def storage_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "documents"
    monkeypatch.setenv("STORAGE_ROOT", str(root))
    get_settings.cache_clear()
    yield root
    get_settings.cache_clear()


def _principal(role: MembershipRole, tenant_id=TEST_TENANT_ID) -> Principal:
    return Principal(
        user_id=uuid4(),
        tenant_id=tenant_id,
        role=role.value,
        email=f"{role.value}@example.com",
        csrf_token="test-csrf",
    )


def _use(role: MembershipRole, tenant_id=TEST_TENANT_ID) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal(role, tenant_id)


def _forbid_model(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbidden(*_args, **_kwargs):
        raise AssertionError("model called")

    monkeypatch.setattr(
        "app.services.llm_understanding_service.LlmUnderstandingService.understand",
        _forbidden,
    )
    monkeypatch.setattr("app.llm.gemini.GeminiProvider.generate_structured", _forbidden)


def _document(db_session: Session, storage_root: Path) -> str:
    service = DocumentService(db_session, storage=LocalFileStorage(storage_root))
    row, _ = service.upload(
        filename=f"{uuid4().hex}.pdf",
        content_type="application/pdf",
        data=PDF + uuid4().bytes,
    )
    return str(row.id)


def _job_count(db_session: Session) -> int:
    return int(db_session.scalar(select(func.count()).select_from(ProcessingJob)) or 0)


def test_llm_understand_reuses_the_active_job_and_reads_do_not_call_the_model(
    api_client: TestClient,
    db_session: Session,
    storage_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_model(monkeypatch)
    document_id = _document(db_session, storage_root)
    first = api_client.post(f"/documents/{document_id}/llm-understand")
    assert first.status_code == 202, first.text
    body = first.json()
    assert body["job_type"] == JobType.LLM_UNDERSTAND.value
    assert body["status"] == JobStatus.QUEUED.value
    assert body["reused_existing"] is False
    before = _job_count(db_session)

    second = api_client.post(f"/documents/{document_id}/llm-understand")
    assert second.status_code == 202
    assert second.json()["id"] == body["id"]
    assert second.json()["reused_existing"] is True
    assert _job_count(db_session) == before

    assert api_client.get(f"/documents/{document_id}").status_code == 200
    assert api_client.get(f"/documents/{document_id}/understanding").status_code == 404
    stored = api_client.get(f"/documents/{document_id}/llm-understanding")
    assert stored.status_code == 404
    assert _job_count(db_session) == before
    assert db_session.scalar(select(func.count()).select_from(LlmExtractionResult)) == 0


def test_failed_ai_job_stays_visible_and_retry_does_not_call_the_model(
    api_client: TestClient,
    db_session: Session,
    storage_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_model(monkeypatch)
    document_id = _document(db_session, storage_root)
    queued = api_client.post(f"/documents/{document_id}/llm-understand")
    job = db_session.get(ProcessingJob, UUID(queued.json()["id"]))
    assert job is not None
    job.status = JobStatus.FAILED.value
    job.error_code = "provider_error"
    job.error_message = "The model provider failed."
    db_session.commit()

    failed = api_client.get(f"/jobs/{job.id}")
    assert failed.status_code == 200
    assert failed.json()["status"] == "failed"
    assert failed.json()["error_code"] == "provider_error"
    assert failed.json()["error_message"] == "The model provider failed."

    retried = api_client.post(f"/jobs/{job.id}/retry")
    assert retried.status_code == 200
    assert retried.json()["status"] == "queued"
    assert db_session.scalar(select(func.count()).select_from(LlmExtractionResult)) == 0


def test_missing_worker_still_queues_ai_extraction_without_calling_the_model(
    api_client: TestClient,
    db_session: Session,
    storage_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_model(monkeypatch)
    health = api_client.get("/health/worker")
    assert health.status_code == 503
    assert health.json()["status"] != "healthy"
    document_id = _document(db_session, storage_root)
    queued = api_client.post(f"/documents/{document_id}/llm-understand")
    assert queued.status_code == 202
    assert queued.json()["status"] == "queued"
    assert db_session.scalar(select(func.count()).select_from(LlmExtractionResult)) == 0


def test_ai_extraction_respects_role_and_tenant(
    api_client: TestClient,
    db_session: Session,
    storage_root: Path,
) -> None:
    document_id = _document(db_session, storage_root)
    _use(MembershipRole.VIEWER)
    assert api_client.post(f"/documents/{document_id}/llm-understand").status_code == 403
    _use(MembershipRole.APPROVER)
    assert api_client.post(f"/documents/{document_id}/llm-understand").status_code == 403
    _use(MembershipRole.OPERATOR)
    allowed = api_client.post(f"/documents/{document_id}/llm-understand")
    assert allowed.status_code == 202

    other = uuid4()
    db_session.add(Tenant(id=other, name="Other tenant"))
    db_session.commit()
    _use(MembershipRole.ADMIN, other)
    hidden = api_client.post(f"/documents/{document_id}/llm-understand")
    assert hidden.status_code == 404


def test_policy_ingest_and_embed_are_explicit_and_permissioned(
    api_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use(MembershipRole.VIEWER)
    assert api_client.post("/policies", json={"name": "Blocked"}).status_code == 403
    _use(MembershipRole.OPERATOR)
    assert api_client.post("/policies", json={"name": "Blocked"}).status_code == 403
    _use(MembershipRole.ADMIN)

    created = api_client.post("/policies", json={"name": "Price policy", "description": "Stored"})
    assert created.status_code == 201, created.text
    policy_id = created.json()["id"]
    version = api_client.post(
        f"/policies/{policy_id}/versions",
        json={
            "version_label": "2026-01",
            "status": "DRAFT",
            "effective_from": "2026-01-01",
            "source_content": "Pending ingestion.",
        },
    )
    assert version.status_code == 201, version.text
    version_id = version.json()["id"]

    calls = {"embed": 0}
    original_embed = PolicyEmbeddingService.embed_version

    def _count_embed(self, *_args, **_kwargs):
        calls["embed"] += 1
        raise AssertionError("embed on read")

    monkeypatch.setattr(PolicyEmbeddingService, "embed_version", _count_embed)
    listed = api_client.get(f"/policies/{policy_id}/versions/{version_id}")
    assert listed.status_code == 200
    assert listed.json()["chunks"] == []
    assert calls["embed"] == 0

    _use(MembershipRole.VIEWER)
    denied = api_client.post(
        f"/policies/{policy_id}/versions/{version_id}/ingest",
        files={"file": ("policy.md", POLICY.encode(), "text/markdown")},
    )
    assert denied.status_code == 403
    assert api_client.post(f"/policies/{policy_id}/versions/{version_id}/embed").status_code == 403

    _use(MembershipRole.ADMIN)
    ingested = api_client.post(
        f"/policies/{policy_id}/versions/{version_id}/ingest",
        files={"file": ("policy.md", POLICY.encode(), "text/markdown")},
    )
    assert ingested.status_code == 200, ingested.text
    assert ingested.json()["status"] == "INGESTED"
    assert ingested.json()["chunks_created"] >= 1

    stored = api_client.get(f"/policies/{policy_id}/versions/{version_id}")
    assert stored.json()["chunks"]
    assert stored.json()["chunks"][0]["embedded_at"] is None
    assert calls["embed"] == 0

    monkeypatch.setattr(PolicyEmbeddingService, "embed_version", original_embed)
    fake = FakeEmbeddingProvider(model="fake-embedding", dimension=DEFAULT_EMBEDDING_DIMENSION)

    def _embed(session: Session, **_kwargs):
        return PolicyEmbeddingService(session, provider=fake)

    monkeypatch.setattr("app.api.routes.policies.PolicyEmbeddingService", _embed)
    embedded = api_client.post(f"/policies/{policy_id}/versions/{version_id}/embed")
    assert embedded.status_code == 200, embedded.text
    assert embedded.json()["status"] == "EMBEDDED"
    assert embedded.json()["chunks_embedded"] >= 1
    refreshed = api_client.get(f"/policies/{policy_id}/versions/{version_id}")
    assert refreshed.json()["chunks"][0]["embedding_model"] == "fake-embedding"
    assert refreshed.json()["chunks"][0]["embedded_at"] is not None


def test_policy_explanation_get_returns_only_persisted_evidence(
    api_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbidden(*_args, **_kwargs):
        raise AssertionError("explanation generated on read")

    monkeypatch.setattr(
        "app.services.policy_grounding_service.PolicyGroundingService.explain_exception",
        _forbidden,
    )
    exception = ReconciliationException(
        exception_type=ExceptionType.PRICE_MISMATCH.value,
        severity=ExceptionSeverity.HIGH.value,
        message="Price differs",
        status=ExceptionStatus.OPEN.value,
        evidence={"expected_unit_price": "10.00", "billed_unit_price": "12.00"},
        fingerprint=f"fp-{uuid4()}",
    )
    db_session.add(exception)
    db_session.flush()
    citation = {
        "section_title": "Rule",
        "content": "Pay the purchase order unit price.",
        "chunk_id": str(uuid4()),
    }
    db_session.add(
        PolicyGroundingResult(
            reconciliation_exception_id=exception.id,
            status=PolicyGroundingStatus.INSUFFICIENT_EVIDENCE.value,
            conclusion="No applicable policy clause was retrieved.",
            explanation="Retrieval did not produce a usable clause.",
            policy_support="",
            limitations="Low-quality retrieval.",
            citations=[],
            retrieved_chunk_ids=[],
            provider_metadata={"secret": "should-not-leak"},
        )
    )
    db_session.add(
        PolicyGroundingResult(
            reconciliation_exception_id=exception.id,
            status=PolicyGroundingStatus.SUPPORTED.value,
            conclusion="The stored clause addresses unit price.",
            explanation="The explanation quotes only the stored clause.",
            policy_support="Pay the purchase order unit price.",
            limitations="",
            citations=[citation],
            retrieved_chunk_ids=[citation["chunk_id"]],
            provider_metadata={"secret": "should-not-leak"},
        )
    )
    db_session.commit()

    _use(MembershipRole.VIEWER)
    denied = api_client.post(
        f"/reconciliation/exceptions/{exception.id}/policy-explanation",
        json={"persist": True},
    )
    assert denied.status_code == 403

    _use(MembershipRole.ADMIN)
    response = api_client.get(f"/reconciliation/exceptions/{exception.id}/policy-grounding")
    assert response.status_code == 200
    items = {row["status"]: row for row in response.json()["items"]}
    insufficient = items["INSUFFICIENT_EVIDENCE"]
    assert insufficient["citations"] == []
    assert insufficient["conclusion"] == "No applicable policy clause was retrieved."
    assert items["SUPPORTED"]["citations"] == [citation]
    assert "should-not-leak" not in response.text
    assert "provider_metadata" not in response.text
    stored_exception = db_session.get(ReconciliationException, exception.id)
    assert stored_exception is not None
    assert stored_exception.status == ExceptionStatus.OPEN.value


def test_risk_get_stays_read_only_and_post_refresh_calculates(
    api_client: TestClient,
    db_session: Session,
) -> None:
    vendor = Vendor(name=f"Vendor {uuid4().hex[:8]}")
    db_session.add(vendor)
    db_session.commit()

    def _profiles() -> int:
        return int(db_session.scalar(select(func.count()).select_from(RiskProfileRecord)) or 0)

    assert _profiles() == 0
    history = api_client.get(f"/risk/profiles/VENDOR/{vendor.id}")
    assert history.status_code == 200
    assert history.json()["current"] is None
    missing = api_client.get(f"/risk/vendors/{vendor.id}")
    assert missing.status_code == 404
    assert _profiles() == 0

    _use(MembershipRole.VIEWER)
    assert api_client.post(f"/risk/vendors/{vendor.id}/refresh").status_code == 403
    assert _profiles() == 0

    _use(MembershipRole.OPERATOR)
    refreshed = api_client.post(
        f"/risk/vendors/{vendor.id}/refresh",
        params={"as_of": "2026-06-01"},
    )
    assert refreshed.status_code == 200, refreshed.text
    note = refreshed.json()["note"].casefold()
    assert "not" in note and "fraud" in note
    assert _profiles() == 1
    stored = api_client.get(f"/risk/vendors/{vendor.id}", params={"as_of": "2026-06-01"})
    assert stored.status_code == 200
    assert stored.json()["score"] == refreshed.json()["score"]
    assert stored.json()["calculated_at"] == refreshed.json()["calculated_at"]
    assert _profiles() == 1


def test_scan_list_does_not_run_and_post_run_is_explicit(
    api_client: TestClient,
    db_session: Session,
) -> None:
    def _scans() -> int:
        return int(db_session.scalar(select(func.count()).select_from(AnomalyScanJob)) or 0)

    assert api_client.get("/anomalies/scans").status_code == 200
    assert _scans() == 0
    _use(MembershipRole.VIEWER)
    assert api_client.post("/anomalies/scans", json={"scan_type": "INVOICE"}).status_code == 403
    assert _scans() == 0

    _use(MembershipRole.OPERATOR)
    created = api_client.post("/anomalies/scans", json={"scan_type": "INVOICE"})
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "PENDING"
    assert created.json()["reused_existing"] is False
    assert _scans() == 1
    row = db_session.get(AnomalyScanJob, UUID(created.json()["scan_id"]))
    assert row is not None
    assert row.completed_at is None

    ran = api_client.post(f"/anomalies/scans/{created.json()['scan_id']}/run")
    assert ran.status_code == 200, ran.text
    assert ran.json()["status"] == "COMPLETED"
    assert ran.json()["anomaly_count"] == 0


def test_decision_trace_exposes_distinct_persisted_actors(
    api_client: TestClient,
    db_session: Session,
) -> None:
    from app.domain.enums import ActionType
    from app.services.resolution_service import ResolutionService

    approver = AuthService(db_session).provision_user(
        email="approver-ws3@example.com",
        password=_PASSWORD,
        role=MembershipRole.ADMIN,
        tenant_id=TEST_TENANT_ID,
    )
    executor = AuthService(db_session).provision_user(
        email="executor-ws3@example.com",
        password=_PASSWORD,
        role=MembershipRole.ADMIN,
        tenant_id=TEST_TENANT_ID,
    )
    exception = ReconciliationException(
        exception_type=ExceptionType.PRICE_MISMATCH.value,
        severity=ExceptionSeverity.HIGH.value,
        message="Price differs",
        status=ExceptionStatus.OPEN.value,
        evidence={"expected_unit_price": "10.00", "billed_unit_price": "12.00"},
        fingerprint=f"fp-{uuid4()}",
    )
    db_session.add(exception)
    db_session.flush()
    plan = ResolutionService(db_session).create_plan(
        reconciliation_exception_id=exception.id,
        reasoning_summary="workstream 3",
        actions=[
            {
                "action_type": ActionType.ROUTE_TO_REVIEW,
                "parameters": {"review_queue": "procurement"},
            }
        ],
    )
    action_id = plan.proposed_actions[0].id
    db_session.commit()

    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=approver.id,
        tenant_id=TEST_TENANT_ID,
        role=MembershipRole.ADMIN.value,
        email=approver.email,
        csrf_token="test-csrf",
    )
    approved = api_client.post(
        f"/resolution-plans/{plan.id}/actions/{action_id}/approve",
        json={"reviewer": "someone-else@example.com", "comment": "ok"},
    )
    assert approved.status_code == 200, approved.text
    own = api_client.post(
        f"/resolution-plans/{plan.id}/actions/{action_id}/execute",
        json={"idempotency_key": "same-user"},
    )
    assert own.status_code == 409

    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=executor.id,
        tenant_id=TEST_TENANT_ID,
        role=MembershipRole.ADMIN.value,
        email=executor.email,
        csrf_token="test-csrf",
    )
    executed = api_client.post(
        f"/resolution-plans/{plan.id}/actions/{action_id}/execute",
        json={"idempotency_key": "different-user"},
    )
    assert executed.status_code == 200, executed.text

    approvals = api_client.get(f"/resolution-plans/{plan.id}/approvals")
    executions = api_client.get(f"/resolution-plans/{plan.id}/executions")
    assert approvals.status_code == 200
    assert executions.status_code == 200
    assert approvals.json()["items"][0]["actor_user_id"] == str(approver.id)
    assert executions.json()["items"][0]["actor_user_id"] == str(executor.id)
    assert approvals.json()["items"][0]["reviewer"] == approver.email
