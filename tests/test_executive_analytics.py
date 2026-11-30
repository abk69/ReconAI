"""Read-only executive dashboard aggregates."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    ActionExecution,
    Document,
    DocumentExtractionResult,
    Invoice,
    PolicyGroundingResult,
    ProcessingJob,
    ProposedAction,
    ReconciliationException,
    ResolutionPlan,
    ReviewTask,
    Tenant,
    Vendor,
)
from app.db.session import get_db
from app.domain.enums import (
    ActionType,
    ExceptionStatus,
    ExecutionStatus,
    InvoiceStatus,
    JobStatus,
    ResolutionPlanStatus,
    ReviewStatus,
)
from app.llm.gemini import GeminiProvider
from app.main import app
from app.services.dashboard_service import build_dashboard_summary
from app.services.reconciliation_service import ReconciliationService

AS_OF = datetime(2026, 10, 29, 12, tzinfo=UTC)


def _client(db_session: Session) -> TestClient:
    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    return TestClient(app)


def _invoice(
    session: Session,
    vendor: Vendor,
    number: str,
    status: str,
    total: str,
    currency: str,
    invoice_date: date,
) -> Invoice:
    invoice = Invoice(
        invoice_number=number,
        vendor_id=vendor.id,
        invoice_date=invoice_date,
        currency=currency,
        status=status,
        subtotal=Decimal(total),
        tax_amount=Decimal("0"),
        total_amount=Decimal(total),
        tenant_id=vendor.tenant_id,
    )
    session.add(invoice)
    session.flush()
    return invoice


def _review(session: Session, status: str, created_at: datetime) -> None:
    document = Document(
        original_filename=f"{status}-{created_at.date().isoformat()}.pdf",
        stored_filename=f"{uuid4().hex}.pdf",
        document_type="INVOICE",
        mime_type="application/pdf",
        file_extension=".pdf",
        file_size=8,
        sha256=uuid4().hex + uuid4().hex,
        storage_path="storage/not-counted",
        status="REVIEW_REQUIRED",
    )
    session.add(document)
    session.flush()
    extraction = DocumentExtractionResult(
        document_id=document.id,
        detected_type="INVOICE",
        outcome="REVIEW_REQUIRED",
    )
    session.add(extraction)
    session.flush()
    session.add(
        ReviewTask(
            document_id=document.id,
            extraction_result_id=extraction.id,
            status=status,
            created_at=created_at,
        )
    )


def _job(
    session: Session,
    status: str,
    created_at: datetime,
    started_at: datetime | None,
    finished_at: datetime | None,
) -> None:
    session.add(
        ProcessingJob(
            job_type="document_understand",
            status=status,
            resource_type="document",
            resource_id=uuid4(),
            idempotency_key=uuid4().hex,
            run_after=created_at,
            created_at=created_at,
            started_at=started_at,
            finished_at=finished_at,
        )
    )


def _counts(session: Session) -> dict[str, int]:
    models = [
        Invoice,
        ReconciliationException,
        ReviewTask,
        ProcessingJob,
        ResolutionPlan,
        PolicyGroundingResult,
        ActionExecution,
    ]
    return {
        model.__tablename__: int(session.scalar(select(func.count()).select_from(model)) or 0)
        for model in models
    }


def test_empty_dashboard_is_zero_without_demo_rows(db_session: Session) -> None:
    summary = build_dashboard_summary(db_session, as_of=AS_OF)
    assert summary.invoice_population.matched_count == 0
    assert summary.invoice_population.exception_count == 0
    assert summary.invoice_population.received_count == 0
    assert summary.invoice_population.match_rate is None
    assert summary.monthly_invoice_totals == []
    assert summary.exception_breakdown == []
    assert summary.open_exception_impact == []
    assert summary.review_age.open_count == 0
    assert summary.job_latency.median_end_to_end_seconds is None
    assert summary.policy_explanations.total == 0
    assert summary.resolution_plans.total == 0


def test_dashboard_metrics_use_authoritative_rows(db_session: Session, monkeypatch) -> None:
    calls: list[str] = []

    def _blocked(*_args, **_kwargs):
        calls.append("called")
        raise AssertionError("dashboard read must not call this")

    monkeypatch.setattr(GeminiProvider, "generate_structured", _blocked)
    monkeypatch.setattr(ReconciliationService, "run", _blocked)

    vendor = Vendor(name="North")
    db_session.add(vendor)
    db_session.flush()
    matched = _invoice(
        db_session, vendor, "M-1", InvoiceStatus.MATCHED.value, "10", "USD", date(2026, 9, 2)
    )
    exception_invoice = _invoice(
        db_session, vendor, "E-1", InvoiceStatus.EXCEPTION.value, "15", "USD", date(2026, 9, 3)
    )
    _invoice(db_session, vendor, "R-1", InvoiceStatus.RECEIVED.value, "3", "USD", date(2026, 9, 4))
    _invoice(db_session, vendor, "EUR-1", InvoiceStatus.MATCHED.value, "7", "EUR", date(2026, 9, 5))
    _invoice(
        db_session, vendor, "OLD-1", InvoiceStatus.MATCHED.value, "99", "USD", date(2024, 1, 1)
    )
    db_session.add_all(
        [
            ReconciliationException(
                exception_type="PRICE_MISMATCH",
                severity="HIGH",
                status=ExceptionStatus.OPEN.value,
                message="Price",
                invoice_id=exception_invoice.id,
                fingerprint="ex-price",
                evidence={},
                source_document_ids=[],
                financial_impact_amount=Decimal("40"),
                financial_impact_currency="USD",
            ),
            ReconciliationException(
                exception_type="PRICE_MISMATCH",
                severity="HIGH",
                status=ExceptionStatus.OPEN.value,
                message="Second row, same invoice",
                invoice_id=exception_invoice.id,
                fingerprint="ex-price-2",
                evidence={},
                source_document_ids=[],
                financial_impact_amount=Decimal("10"),
                financial_impact_currency="USD",
            ),
            ReconciliationException(
                exception_type="TAX_MISMATCH",
                severity="MEDIUM",
                status=ExceptionStatus.RESOLVED.value,
                message="Tax",
                invoice_id=exception_invoice.id,
                fingerprint="ex-tax",
                evidence={},
                source_document_ids=[],
                financial_impact_amount=Decimal("5"),
                financial_impact_currency="EUR",
            ),
            ReconciliationException(
                exception_type="MISSING_DOCUMENT",
                severity="CRITICAL",
                status=ExceptionStatus.OPEN.value,
                message="Missing",
                invoice_id=matched.id,
                fingerprint="ex-missing",
                evidence={},
                source_document_ids=[],
            ),
        ]
    )
    _review(db_session, ReviewStatus.PENDING.value, AS_OF - timedelta(days=1))
    _review(db_session, ReviewStatus.IN_REVIEW.value, AS_OF - timedelta(days=5))
    _review(db_session, ReviewStatus.PENDING.value, AS_OF - timedelta(days=20))
    _review(db_session, ReviewStatus.APPROVED.value, AS_OF - timedelta(days=20))

    origin = datetime(2026, 10, 1, tzinfo=UTC)
    _job(
        db_session,
        JobStatus.SUCCEEDED.value,
        origin,
        origin + timedelta(seconds=10),
        origin + timedelta(seconds=40),
    )
    _job(
        db_session,
        JobStatus.SUCCEEDED.value,
        origin,
        origin + timedelta(seconds=30),
        origin + timedelta(seconds=40),
    )
    _job(
        db_session,
        JobStatus.FAILED.value,
        origin,
        origin + timedelta(seconds=20),
        origin + timedelta(seconds=40),
    )
    _job(db_session, JobStatus.SUCCEEDED.value, origin, None, None)
    _job(
        db_session,
        JobStatus.CANCELLED.value,
        origin + timedelta(seconds=50),
        origin + timedelta(seconds=40),
        origin,
    )
    _job(db_session, JobStatus.RUNNING.value, origin, origin + timedelta(seconds=1), None)

    open_exception = db_session.scalar(
        select(ReconciliationException).where(ReconciliationException.fingerprint == "ex-price")
    )
    assert open_exception is not None
    plan = ResolutionPlan(
        reconciliation_exception_id=open_exception.id,
        status=ResolutionPlanStatus.PROPOSED.value,
        planning_key="plan-analytics",
    )
    db_session.add(plan)
    db_session.flush()
    action = ProposedAction(
        resolution_plan_id=plan.id,
        action_type=ActionType.ROUTE_TO_REVIEW.value,
        action_order=1,
    )
    db_session.add(action)
    db_session.flush()
    db_session.add(
        ActionExecution(
            proposed_action_id=action.id,
            execution_status=ExecutionStatus.SUCCEEDED.value,
            idempotency_key="exec-analytics",
        )
    )
    db_session.add(
        PolicyGroundingResult(
            reconciliation_exception_id=open_exception.id,
            status="SUPPORTED",
            conclusion="Stored explanation",
            explanation="Persisted only",
        )
    )
    other = Tenant(id=uuid4(), name="Other")
    db_session.add(other)
    db_session.flush()
    other_vendor = Vendor(name="Other vendor", tenant_id=other.id)
    db_session.add(other_vendor)
    db_session.flush()
    _invoice(
        db_session,
        other_vendor,
        "HIDDEN",
        InvoiceStatus.MATCHED.value,
        "1000",
        "GBP",
        date(2026, 9, 6),
    )
    db_session.commit()
    before = _counts(db_session)

    summary = build_dashboard_summary(db_session, as_of=AS_OF)
    population = summary.invoice_population
    assert population.matched_count == 3
    assert population.exception_count == 1
    assert population.received_count == 1
    assert population.match_rate == Decimal("75.00")
    months = {(row.month, row.currency): row for row in summary.monthly_invoice_totals}
    assert months[("2026-09", "USD")].invoice_count == 3
    assert months[("2026-09", "USD")].total_amount == Decimal("28.0000")
    assert months[("2026-09", "EUR")].total_amount == Decimal("7.0000")
    assert ("2024-01", "USD") not in months
    assert "GBP" not in {row.currency for row in summary.monthly_invoice_totals}

    breakdown = {(row.exception_type, row.severity): row for row in summary.exception_breakdown}
    assert breakdown[("PRICE_MISMATCH", "HIGH")].open_count == 2
    assert breakdown[("PRICE_MISMATCH", "HIGH")].resolved_count == 0
    assert breakdown[("TAX_MISMATCH", "MEDIUM")].resolved_count == 1
    assert breakdown[("TAX_MISMATCH", "MEDIUM")].open_count == 0
    impacts = {row.currency: row for row in summary.open_exception_impact}
    assert impacts["USD"].amount == Decimal("50.0000")
    assert impacts["USD"].exception_count == 2
    assert "EUR" not in impacts

    assert summary.review_age.open_count == 3
    assert summary.review_age.days_0_to_2 == 1
    assert summary.review_age.days_3_to_7 == 1
    assert summary.review_age.days_8_plus == 1
    assert summary.job_latency.median_queue_wait_seconds == Decimal("20.000")
    assert summary.job_latency.queue_wait_sample_count == 3
    assert summary.job_latency.median_processing_seconds == Decimal("20.000")
    assert summary.job_latency.processing_sample_count == 3
    assert summary.job_latency.median_end_to_end_seconds == Decimal("40.000")
    assert summary.job_latency.end_to_end_sample_count == 3
    assert summary.processing_jobs.counts[JobStatus.RUNNING.value] == 1
    assert summary.resolution_plans.counts[ResolutionPlanStatus.PROPOSED.value] == 1
    assert summary.action_executions.counts[ExecutionStatus.SUCCEEDED.value] == 1
    assert summary.policy_explanations.counts["SUPPORTED"] == 1
    assert summary.policy_explanations.total == 1

    client = _client(db_session)
    try:
        response = client.get("/dashboard/summary")
        assert response.status_code == 200
        body = response.json()
        assert body["invoice_population"]["received_count"] == 1
        assert "GBP" not in response.text
        assert "HIDDEN" not in response.text
        assert _counts(db_session) == before
        assert calls == []
    finally:
        app.dependency_overrides.clear()
