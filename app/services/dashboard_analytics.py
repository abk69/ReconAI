"""Read-only executive aggregates. No reconciliation, jobs, risk, or Gemini."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    ActionExecution,
    Invoice,
    PolicyGroundingResult,
    ProcessingJob,
    ReconciliationException,
    ResolutionPlan,
    ReviewTask,
)
from app.domain.enums import (
    ExceptionStatus,
    ExecutionStatus,
    InvoiceStatus,
    JobStatus,
    ResolutionPlanStatus,
    ReviewStatus,
)
from app.llm.grounding_schemas import PolicyGroundingStatus
from app.schemas.dashboard import (
    CountMap,
    CurrencyMonthTotal,
    ExceptionBreakdownItem,
    ImpactByCurrency,
    InvoicePopulation,
    JobLatency,
    ReviewAgeBuckets,
)

_OPEN_EXCEPTION = (ExceptionStatus.OPEN.value, ExceptionStatus.IN_REVIEW.value)
_RESOLVED_EXCEPTION = (ExceptionStatus.RESOLVED.value, ExceptionStatus.DISMISSED.value)
_OPEN_REVIEW = (ReviewStatus.PENDING.value, ReviewStatus.IN_REVIEW.value)
_TERMINAL_JOBS = (
    JobStatus.SUCCEEDED.value,
    JobStatus.FAILED.value,
    JobStatus.CANCELLED.value,
)
_MONTHS = 12
_SECONDS = Decimal("0.001")


def _dialect(session: Session) -> str:
    bind = session.get_bind()
    if bind is None:
        return "sqlite"
    return bind.dialect.name


def _zero_fill(keys: list[str], rows: list[tuple[object, int]]) -> CountMap:
    counts = {key: 0 for key in keys}
    for value, count in rows:
        counts[str(value)] = int(count)
    return CountMap(total=sum(counts.values()), counts=counts)


def _grouped_counts(session: Session, column: object, keys: list[str]) -> CountMap:
    rows = list(session.execute(select(column, func.count()).group_by(column)).all())
    return _zero_fill(keys, [(value, int(count)) for value, count in rows])


def invoice_population(session: Session) -> tuple[CountMap, InvoicePopulation]:
    counts = _grouped_counts(session, Invoice.status, [item.value for item in InvoiceStatus])
    matched = counts.counts.get(InvoiceStatus.MATCHED.value, 0)
    exceptions = counts.counts.get(InvoiceStatus.EXCEPTION.value, 0)
    received = counts.counts.get(InvoiceStatus.RECEIVED.value, 0)
    denominator = matched + exceptions
    rate: Decimal | None = None
    if denominator:
        rate = (Decimal(matched) * Decimal(100) / Decimal(denominator)).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
    return counts, InvoicePopulation(
        matched_count=matched,
        exception_count=exceptions,
        received_count=received,
        match_rate=rate,
    )


def _window_start(as_of: datetime) -> datetime:
    month_index = as_of.year * 12 + (as_of.month - 1) - (_MONTHS - 1)
    year, month_zero = divmod(month_index, 12)
    return datetime(year, month_zero + 1, 1, tzinfo=UTC)


def monthly_invoice_totals(session: Session, as_of: datetime) -> list[CurrencyMonthTotal]:
    """Trailing 12 calendar months of invoice_date, grouped by currency."""
    start = _window_start(as_of).date()
    end = as_of.date()
    if _dialect(session) == "postgresql":
        month = func.to_char(Invoice.invoice_date, "YYYY-MM")
    else:
        month = func.strftime("%Y-%m", Invoice.invoice_date)
    rows = session.execute(
        select(
            Invoice.currency,
            month,
            func.count(),
            func.coalesce(func.sum(Invoice.total_amount), 0),
        )
        .where(
            Invoice.invoice_date >= start,
            Invoice.invoice_date <= end,
            Invoice.currency.is_not(None),
            func.length(Invoice.currency) == 3,
        )
        .group_by(Invoice.currency, month)
        .order_by(month, Invoice.currency)
    ).all()
    totals: list[CurrencyMonthTotal] = []
    for currency, month_key, count, amount in rows:
        if currency is None or month_key is None:
            continue
        totals.append(
            CurrencyMonthTotal(
                currency=str(currency),
                month=str(month_key),
                invoice_count=int(count),
                total_amount=Decimal(amount).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
            )
        )
    return totals


def exception_breakdown(session: Session) -> list[ExceptionBreakdownItem]:
    rows = session.execute(
        select(
            ReconciliationException.exception_type,
            ReconciliationException.severity,
            ReconciliationException.status,
            func.count(),
        ).group_by(
            ReconciliationException.exception_type,
            ReconciliationException.severity,
            ReconciliationException.status,
        )
    ).all()
    folded: dict[tuple[str, str], list[int]] = {}
    for exception_type, severity, status, count in rows:
        key = (str(exception_type), str(severity))
        open_count, resolved_count = folded.setdefault(key, [0, 0])
        if status in _OPEN_EXCEPTION:
            open_count += int(count)
        elif status in _RESOLVED_EXCEPTION:
            resolved_count += int(count)
        folded[key] = [open_count, resolved_count]
    return [
        ExceptionBreakdownItem(
            exception_type=exception_type,
            severity=severity,
            open_count=open_count,
            resolved_count=resolved_count,
        )
        for (exception_type, severity), (open_count, resolved_count) in sorted(folded.items())
    ]


def open_exception_impact(session: Session) -> list[ImpactByCurrency]:
    rows = session.execute(
        select(
            ReconciliationException.financial_impact_currency,
            func.coalesce(func.sum(ReconciliationException.financial_impact_amount), 0),
            func.count(),
        )
        .where(
            ReconciliationException.status.in_(_OPEN_EXCEPTION),
            ReconciliationException.financial_impact_amount.is_not(None),
            ReconciliationException.financial_impact_currency.is_not(None),
        )
        .group_by(ReconciliationException.financial_impact_currency)
        .order_by(ReconciliationException.financial_impact_currency)
    ).all()
    return [
        ImpactByCurrency(
            currency=str(currency),
            amount=Decimal(amount).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
            exception_count=int(count),
        )
        for currency, amount, count in rows
        if currency
    ]


def review_age(session: Session, as_of: datetime) -> ReviewAgeBuckets:
    dialect = _dialect(session)
    if dialect == "postgresql":
        age = func.floor(func.extract("epoch", as_of - ReviewTask.created_at) / 86400)
    else:
        age = func.floor(func.julianday(as_of) - func.julianday(ReviewTask.created_at))
    labeled = (
        select(age.label("age_days"))
        .where(ReviewTask.status.in_(_OPEN_REVIEW))
        .subquery()
    )
    days = labeled.c.age_days
    row = session.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((and_(days >= 0, days <= 2), 1), else_=0)), 0),
            func.coalesce(func.sum(case((and_(days >= 3, days <= 7), 1), else_=0)), 0),
            func.coalesce(func.sum(case((days >= 8, 1), else_=0)), 0),
            func.coalesce(func.sum(case((or_(days < 0, days.is_(None)), 1), else_=0)), 0),
        )
    ).one()
    return ReviewAgeBuckets(
        open_count=int(row[0] or 0),
        days_0_to_2=int(row[1] or 0),
        days_3_to_7=int(row[2] or 0),
        days_8_plus=int(row[3] or 0),
        excluded_count=int(row[4] or 0),
    )


def _seconds_between(start: object, end: object, dialect: str) -> object:
    if dialect == "postgresql":
        return func.extract("epoch", end - start)  # type: ignore[operator]
    return (func.julianday(end) - func.julianday(start)) * 86400


def _median(session: Session, seconds: object, filters: list[object]) -> tuple[Decimal | None, int]:
    sample = session.scalar(select(func.count()).select_from(ProcessingJob).where(*filters))
    count = int(sample or 0)
    if count == 0:
        return None, 0
    numbered = (
        select(
            seconds.label("seconds"),  # type: ignore[attr-defined]
            func.row_number().over(order_by=seconds).label("rn"),
            func.count().over().label("cnt"),
        )
        .where(*filters)
        .subquery()
    )
    low = func.floor((numbered.c.cnt + 1) / 2)
    high = func.floor((numbered.c.cnt + 2) / 2)
    value = session.scalar(
        select(func.avg(numbered.c.seconds)).where((numbered.c.rn == low) | (numbered.c.rn == high))
    )
    if value is None:
        return None, count
    measured = Decimal(str(value)).quantize(_SECONDS, rounding=ROUND_HALF_UP)
    return measured, count


def job_metrics(session: Session) -> tuple[CountMap, JobLatency]:
    counts = _grouped_counts(session, ProcessingJob.status, [item.value for item in JobStatus])
    dialect = _dialect(session)
    queue = _seconds_between(ProcessingJob.created_at, ProcessingJob.started_at, dialect)
    processing = _seconds_between(ProcessingJob.started_at, ProcessingJob.finished_at, dialect)
    end_to_end = _seconds_between(ProcessingJob.created_at, ProcessingJob.finished_at, dialect)
    terminal = ProcessingJob.status.in_(_TERMINAL_JOBS)
    queue_median, queue_count = _median(
        session,
        queue,
        [
            terminal,
            ProcessingJob.created_at.is_not(None),
            ProcessingJob.started_at.is_not(None),
            queue >= 0,  # type: ignore[operator]
        ],
    )
    processing_median, processing_count = _median(
        session,
        processing,
        [
            terminal,
            ProcessingJob.started_at.is_not(None),
            ProcessingJob.finished_at.is_not(None),
            processing >= 0,  # type: ignore[operator]
        ],
    )
    end_median, end_count = _median(
        session,
        end_to_end,
        [
            terminal,
            ProcessingJob.created_at.is_not(None),
            ProcessingJob.finished_at.is_not(None),
            end_to_end >= 0,  # type: ignore[operator]
        ],
    )
    return counts, JobLatency(
        median_queue_wait_seconds=queue_median,
        median_processing_seconds=processing_median,
        median_end_to_end_seconds=end_median,
        queue_wait_sample_count=queue_count,
        processing_sample_count=processing_count,
        end_to_end_sample_count=end_count,
    )


def resolution_counts(session: Session) -> tuple[CountMap, CountMap]:
    plans = _grouped_counts(
        session, ResolutionPlan.status, [item.value for item in ResolutionPlanStatus]
    )
    executions = _grouped_counts(
        session,
        ActionExecution.execution_status,
        [item.value for item in ExecutionStatus],
    )
    return plans, executions


def policy_explanation_counts(session: Session) -> CountMap:
    """Persisted policy explanations only. Searches are not explanation rows."""
    return _grouped_counts(
        session,
        PolicyGroundingResult.status,
        [item.value for item in PolicyGroundingStatus],
    )
