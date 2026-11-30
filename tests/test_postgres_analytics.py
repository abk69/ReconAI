"""PostgreSQL execution of the dashboard aggregates. SQLite covers the same rules."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import (
    Document,
    DocumentExtractionResult,
    Invoice,
    ProcessingJob,
    ReviewTask,
    Tenant,
    Vendor,
)
from app.db.tenant_filter import reset_tenant_id, set_tenant_id
from app.domain.enums import InvoiceStatus, JobStatus, ReviewStatus
from app.services.dashboard_service import build_dashboard_summary

pytestmark = pytest.mark.postgres

AS_OF = datetime(2026, 10, 29, 12, tzinfo=UTC)


def test_postgres_dashboard_sql_matches_the_metric_rules() -> None:
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgresql"):
        pytest.skip("DATABASE_URL is not PostgreSQL")
    engine = create_engine(url)
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, expire_on_commit=False)
    tenant_id = uuid4()
    token = set_tenant_id(tenant_id)
    try:
        tenant = Tenant(id=tenant_id, name="Analytics")
        session.add(tenant)
        session.flush()
        vendor = Vendor(name="Analytics vendor")
        session.add(vendor)
        session.flush()
        for number, status, total, currency in (
            ("PG-M", InvoiceStatus.MATCHED.value, "10", "USD"),
            ("PG-E", InvoiceStatus.EXCEPTION.value, "15", "USD"),
            ("PG-R", InvoiceStatus.RECEIVED.value, "3", "EUR"),
        ):
            session.add(
                Invoice(
                    invoice_number=number,
                    vendor_id=vendor.id,
                    invoice_date=date(2026, 9, 2),
                    currency=currency,
                    status=status,
                    subtotal=Decimal(total),
                    tax_amount=Decimal("0"),
                    total_amount=Decimal(total),
                )
            )
        document = Document(
            original_filename="review.pdf",
            stored_filename="review.pdf",
            document_type="INVOICE",
            mime_type="application/pdf",
            file_extension=".pdf",
            file_size=4,
            sha256="a" * 64,
            storage_path="storage/review",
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
                status=ReviewStatus.PENDING.value,
                created_at=AS_OF - timedelta(days=1),
            )
        )
        origin = datetime(2026, 10, 1, tzinfo=UTC)
        for wait, processing in ((10, 30), (30, 10), (20, 20)):
            session.add(
                ProcessingJob(
                    job_type="document_understand",
                    status=JobStatus.SUCCEEDED.value,
                    resource_type="document",
                    resource_id=uuid4(),
                    idempotency_key=uuid4().hex,
                    run_after=origin,
                    created_at=origin,
                    started_at=origin + timedelta(seconds=wait),
                    finished_at=origin + timedelta(seconds=wait + processing),
                )
            )
        session.flush()
        summary = build_dashboard_summary(session, as_of=AS_OF)
        assert summary.invoice_population.matched_count == 1
        assert summary.invoice_population.exception_count == 1
        assert summary.invoice_population.received_count == 1
        assert summary.invoice_population.match_rate == Decimal("50.00")
        totals = {
            (row.month, row.currency): row.total_amount
            for row in summary.monthly_invoice_totals
        }
        assert totals[("2026-09", "USD")] == Decimal("25.0000")
        assert totals[("2026-09", "EUR")] == Decimal("3.0000")
        assert summary.review_age.days_0_to_2 == 1
        assert summary.review_age.open_count == 1
        assert summary.job_latency.median_queue_wait_seconds == Decimal("20.000")
        assert summary.job_latency.median_processing_seconds == Decimal("20.000")
        assert summary.job_latency.median_end_to_end_seconds == Decimal("40.000")
        assert summary.job_latency.end_to_end_sample_count == 3
    finally:
        reset_tenant_id(token)
        session.close()
        transaction.rollback()
        connection.close()
        engine.dispose()
