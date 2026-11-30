"""Release regressions that the earlier suites do not already lock down."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_principal
from app.core.config import get_settings
from app.db.models import (
    ActionExecution,
    Document,
    DocumentExtractionResult,
    Invoice,
    PolicyGroundingResult,
    ProcessingJob,
    ReconciliationException,
    RiskProfileRecord,
    Tenant,
)
from app.db.tenant_filter import reset_tenant_id, set_tenant_id
from app.domain.enums import (
    ActionType,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    InvoiceEntryOrigin,
    InvoiceStatus,
    JobType,
    MembershipRole,
)
from app.identity.service import AuthService
from app.main import app
from app.services.document_service import DocumentService
from app.services.job_service import JobService
from app.services.procurement_service import ProcurementService
from app.services.resolution_execution_service import ResolutionExecutionService
from app.services.resolution_service import ResolutionService
from app.storage.local import LocalFileStorage
from app.workers.runner import run_available
from tests.conftest import TEST_TENANT_ID
from tests.test_validation_workflow import _make_pdf, _purchase_order

_PASSWORD = "another-strong-pass"
PDF = _make_pdf(_purchase_order())


@pytest.fixture
def storage_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "documents"
    monkeypatch.setenv("STORAGE_ROOT", str(root))
    get_settings.cache_clear()
    yield root
    get_settings.cache_clear()


def _override_db(session: Session) -> None:
    def _db():
        yield session

    app.dependency_overrides[get_db] = _db


def _counts(session: Session) -> tuple[int, int, int, int, int, int]:
    tables = (
        Invoice,
        ReconciliationException,
        ProcessingJob,
        PolicyGroundingResult,
        ActionExecution,
        RiskProfileRecord,
    )
    return tuple(session.scalar(select(func.count()).select_from(table)) or 0 for table in tables)


def test_invalid_session_and_missing_csrf_are_rejected(
    db_session: Session, storage_root: Path
) -> None:
    app.dependency_overrides.pop(get_principal, None)
    _override_db(db_session)
    client = TestClient(app)
    try:
        AuthService(db_session).bootstrap(
            email="csrf-admin@example.com",
            password="correct-horse-battery",
            tenant_name="CSRF tenant",
        )
        anonymous = client.get("/documents")
        assert anonymous.status_code == 401
        client.cookies.set("reconai_session", "not-a-session")
        invalid = client.get("/auth/me")
        assert invalid.status_code == 401
        client.cookies.clear()
        logged_in = client.post(
            "/auth/login",
            json={"email": "csrf-admin@example.com", "password": "correct-horse-battery"},
        )
        assert logged_in.status_code == 200, logged_in.text
        denied = client.post(
            "/documents",
            files={"file": ("a.pdf", PDF, "application/pdf")},
        )
        assert denied.status_code == 403, denied.text
        assert db_session.scalar(select(func.count()).select_from(Document)) == 0
        listed = client.get("/documents")
        assert listed.status_code == 200
        assert listed.json()["total"] == 0
    finally:
        client.cookies.clear()
        app.dependency_overrides.pop(get_db, None)


def test_reads_do_not_change_business_rows(db_session: Session) -> None:
    _override_db(db_session)
    client = TestClient(app)
    try:
        before = _counts(db_session)
        for path in (
            "/dashboard/summary",
            "/documents",
            "/invoices",
            "/reconciliation/exceptions",
            "/policies",
            "/resolution-plans",
            "/jobs",
        ):
            response = client.get(path)
            assert response.status_code == 200, response.text
        missing = uuid4()
        assert client.get(f"/risk/vendors/{missing}").status_code == 404
        assert client.get(f"/risk/profiles/VENDOR/{missing}").status_code == 404
        assert _counts(db_session) == before
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_other_tenant_cannot_read_or_mutate_workflow_records(
    db_session: Session,
) -> None:
    vendor = ProcurementService(db_session).create_vendor(name="Hidden vendor")
    invoice = ProcurementService(db_session).create_invoice(
        invoice_number="INV-HIDDEN",
        vendor_id=vendor.id,
        invoice_date=date(2026, 9, 15),
        status=InvoiceStatus.EXCEPTION,
        total_amount=Decimal("15.0000"),
        entry_origin=InvoiceEntryOrigin.MANUAL.value,
    )
    exception = ReconciliationException(
        exception_type=ExceptionType.PRICE_MISMATCH.value,
        severity=ExceptionSeverity.HIGH.value,
        message="Hidden price difference",
        status=ExceptionStatus.OPEN.value,
        evidence={"expected_unit_price": "12.00"},
        fingerprint=f"fp-{uuid4()}",
        invoice_id=invoice.id,
        financial_impact_amount=Decimal("15.0000"),
        financial_impact_currency="USD",
    )
    db_session.add(exception)
    db_session.flush()
    plan = ResolutionService(db_session).create_plan(
        reconciliation_exception_id=exception.id,
        reasoning_summary="hidden",
        actions=[
            {
                "action_type": ActionType.ROUTE_TO_REVIEW,
                "parameters": {"review_queue": "procurement"},
            }
        ],
    )
    profile = RiskProfileRecord(
        entity_type="VENDOR",
        entity_id=vendor.id,
        score=73,
        risk_band="HIGH",
        score_version="release",
        as_of=date(2026, 10, 1),
        calculated_at=datetime.now(UTC),
        signal_count=0,
        breakdown={},
        fingerprint=f"risk-{uuid4()}",
    )
    db_session.add(profile)
    job, _reused = JobService(db_session).enqueue(
        job_type=JobType.DOCUMENT_UNDERSTAND,
        resource_type="document",
        resource_id=uuid4(),
    )
    db_session.commit()
    other = uuid4()
    db_session.add(Tenant(id=other, name="Other release tenant"))
    db_session.commit()
    AuthService(db_session).provision_user(
        email="other-release@example.com",
        password=_PASSWORD,
        role=MembershipRole.ADMIN,
        tenant_id=other,
    )
    app.dependency_overrides.pop(get_principal, None)
    _override_db(db_session)
    client = TestClient(app)
    try:
        logged_in = client.post(
            "/auth/login",
            json={"email": "other-release@example.com", "password": _PASSWORD},
        )
        assert logged_in.status_code == 200, logged_in.text
        csrf = logged_in.cookies.get("reconai_csrf")
        hidden = [
            f"/invoices/{invoice.id}",
            f"/reconciliation/exceptions/{exception.id}",
            f"/resolution-plans/{plan.id}",
            f"/risk/vendors/{vendor.id}",
            f"/risk/profiles/VENDOR/{vendor.id}",
            f"/jobs/{job.id}",
        ]
        for path in hidden:
            response = client.get(path)
            assert response.status_code == 404, path
            assert "Hidden price difference" not in response.text
            assert "HIGH" not in response.text
        action_id = plan.proposed_actions[0].id
        mutated = client.post(
            f"/resolution-plans/{plan.id}/actions/{action_id}/execute",
            json={"idempotency_key": "other-tenant"},
            headers={"X-CSRF-Token": csrf or ""},
        )
        assert mutated.status_code == 404, mutated.text
        reconciled = client.post(
            "/reconciliation/run",
            json={"invoice_id": str(invoice.id)},
            headers={"X-CSRF-Token": csrf or ""},
        )
        assert reconciled.status_code == 404, reconciled.text
        retried = client.post(
            f"/jobs/{job.id}/retry",
            headers={"X-CSRF-Token": csrf or ""},
        )
        assert retried.status_code == 404, retried.text
        assert db_session.scalar(select(func.count()).select_from(ActionExecution)) == 0
    finally:
        client.cookies.clear()
        app.dependency_overrides.pop(get_db, None)


def test_worker_binds_the_job_tenant_before_understanding(
    db_session: Session, storage_root: Path
) -> None:
    service = DocumentService(db_session, storage=LocalFileStorage(storage_root))
    document, _duplicate = service.upload(
        filename="po.pdf",
        content_type="application/pdf",
        data=PDF,
    )
    job, _reused = JobService(db_session).enqueue(
        job_type=JobType.DOCUMENT_UNDERSTAND,
        resource_type="document",
        resource_id=document.id,
    )
    db_session.commit()
    other = uuid4()
    db_session.add(Tenant(id=other, name="Worker other"))
    db_session.commit()
    token = set_tenant_id(other)
    try:
        assert run_available(db_session, worker_id="release-worker") == 1
    finally:
        reset_tenant_id(token)
    db_session.refresh(job)
    assert job.status == "succeeded"
    owned = set_tenant_id(TEST_TENANT_ID)
    try:
        stored = db_session.scalar(
            select(DocumentExtractionResult).where(
                DocumentExtractionResult.document_id == document.id
            )
        )
        assert stored is not None
    finally:
        reset_tenant_id(owned)
    outsider = set_tenant_id(other)
    try:
        assert db_session.get(DocumentExtractionResult, stored.id) is None
    finally:
        reset_tenant_id(outsider)


def _execute_plan(session: Session, key: str) -> ActionExecution:
    exception = ReconciliationException(
        exception_type=ExceptionType.OTHER.value,
        severity=ExceptionSeverity.MEDIUM.value,
        message="Idempotency fixture",
        status=ExceptionStatus.OPEN.value,
        evidence={},
        fingerprint=f"fp-{uuid4()}",
    )
    session.add(exception)
    session.flush()
    plan = ResolutionService(session).create_plan(
        reconciliation_exception_id=exception.id,
        reasoning_summary="idempotency",
        actions=[
            {
                "action_type": ActionType.ROUTE_TO_REVIEW,
                "parameters": {"review_queue": "procurement"},
            }
        ],
    )
    action_id = plan.proposed_actions[0].id
    ResolutionService(session).approve_action(
        plan.id,
        action_id,
        reviewer="qa",
        actor_user_id=None,
        comment="ok",
    )
    return ResolutionExecutionService(session).execute_action(
        plan.id,
        action_id,
        idempotency_key=key,
        executor_user_id=None,
    )


def test_same_execution_key_is_isolated_between_tenants(db_session: Session) -> None:
    first = _execute_plan(db_session, "shared-release-key")
    other = uuid4()
    db_session.add(Tenant(id=other, name="Idempotency other"))
    db_session.commit()
    token = set_tenant_id(other)
    try:
        second = _execute_plan(db_session, "shared-release-key")
    finally:
        reset_tenant_id(token)
    assert first.id != second.id
    assert first.idempotency_key == second.idempotency_key == "shared-release-key"
