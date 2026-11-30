"""Read-only executive dashboard contracts (M10.2)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CountMap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int = Field(ge=0)
    counts: dict[str, int]


class DashboardExceptionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    exception_type: str
    severity: str
    status: str
    message: str
    invoice_number: str | None = None
    po_number: str | None = None
    grn_number: str | None = None
    created_at: datetime


class DashboardRiskProfileItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    entity_type: str
    entity_id: UUID
    score: int = Field(ge=0, le=100)
    risk_band: str
    score_version: str
    as_of: str
    signal_count: int = Field(ge=0)
    calculated_at: datetime


class DashboardReviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    status: str
    priority: str
    reason: str | None = None
    document_filename: str
    created_at: datetime


class DashboardActivityItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    record_id: UUID
    occurred_at: datetime
    title: str
    detail: str


class InvoicePopulation(BaseModel):
    """Authoritative invoice rows only. Candidates are not included."""

    model_config = ConfigDict(extra="forbid")

    matched_count: int = Field(ge=0)
    exception_count: int = Field(ge=0)
    received_count: int = Field(ge=0)
    # MATCHED / (MATCHED + EXCEPTION) * 100. Null when the denominator is zero.
    match_rate: Decimal | None = None


class CurrencyMonthTotal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: str
    month: str
    invoice_count: int = Field(ge=0)
    total_amount: Decimal


class ExceptionBreakdownItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exception_type: str
    severity: str
    open_count: int = Field(ge=0)
    resolved_count: int = Field(ge=0)


class ReviewAgeBuckets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    open_count: int = Field(ge=0)
    days_0_to_2: int = Field(ge=0)
    days_3_to_7: int = Field(ge=0)
    days_8_plus: int = Field(ge=0)
    excluded_count: int = Field(ge=0)


class ImpactByCurrency(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: str
    amount: Decimal
    exception_count: int = Field(ge=0)


class JobLatency(BaseModel):
    """Medians in seconds over terminal jobs with a non-negative duration."""

    model_config = ConfigDict(extra="forbid")

    median_queue_wait_seconds: Decimal | None = None
    median_processing_seconds: Decimal | None = None
    median_end_to_end_seconds: Decimal | None = None
    queue_wait_sample_count: int = Field(ge=0)
    processing_sample_count: int = Field(ge=0)
    end_to_end_sample_count: int = Field(ge=0)


class DashboardSummaryResponse(BaseModel):
    """Aggregates of persisted records. Not a recalculation of financial truth."""

    model_config = ConfigDict(extra="forbid")

    as_of: datetime
    documents: CountMap
    invoices: CountMap
    invoice_population: InvoicePopulation
    monthly_invoice_totals: list[CurrencyMonthTotal]
    exception_breakdown: list[ExceptionBreakdownItem]
    open_exception_impact: list[ImpactByCurrency]
    review_age: ReviewAgeBuckets
    processing_jobs: CountMap
    job_latency: JobLatency
    resolution_plans: CountMap
    action_executions: CountMap
    policy_explanations: CountMap
    reconciliation_exceptions: CountMap
    exception_severity: CountMap
    open_exception_count: int = Field(ge=0)
    in_review_exception_count: int = Field(ge=0)
    open_exceptions: list[DashboardExceptionItem]
    anomaly_signals: CountMap
    risk_profiles: CountMap
    high_or_critical_risk_count: int = Field(ge=0)
    latest_risk_profiles: list[DashboardRiskProfileItem]
    review_tasks: CountMap
    pending_review_count: int = Field(ge=0)
    pending_reviews: list[DashboardReviewItem]
    recent_activity: list[DashboardActivityItem]
    monthly_total_note: str
    impact_note: str
    job_latency_note: str
    policy_note: str
    reconciliation_note: str
    risk_note: str
    review_note: str
    document_note: str
