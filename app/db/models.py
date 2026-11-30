"""SQLAlchemy ORM models for the procurement domain.

These tables store the financial facts that the deterministic reconciliation
engine will consume. Monetary columns use ``Numeric`` (never float).
Evidence is stored as JSON/JSONB for auditability.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.db.base import Base
from app.db.mixins import TenantScoped
from app.db.tenant_filter import install_tenant_filter
from app.domain.enums import (
    ActionType,
    ApprovalDecision,
    DocumentStatus,
    DocumentType,
    EscalationPriority,
    EscalationStatus,
    ExceptionReviewRouteStatus,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    ExecutionStatus,
    GoodsReceiptStatus,
    InvoiceStatus,
    PolicyVersionStatus,
    ProposedActionStatus,
    PurchaseOrderStatus,
    ResolutionPlanStatus,
    ReviewAction,
    ReviewPriority,
    ReviewStatus,
    WorkflowRequestStatus,
)
from app.embeddings.constants import DEFAULT_EMBEDDING_DIMENSION


def _scoped_key(prefix: str, column: str) -> tuple[Index, Index]:
    """One key per tenant, and one key among rows that still have no tenant.

    PostgreSQL and SQLite both treat NULL as distinct in a normal unique
    constraint, which would let two unassigned rows share a key.
    """
    assigned = f"tenant_id IS NOT NULL AND {column} IS NOT NULL"
    legacy = f"tenant_id IS NULL AND {column} IS NOT NULL"
    return (
        Index(
            f"uq_{prefix}_tenant_{column}",
            "tenant_id",
            column,
            unique=True,
            sqlite_where=text(assigned),
            postgresql_where=text(assigned),
        ),
        Index(
            f"uq_{prefix}_legacy_{column}",
            column,
            unique=True,
            sqlite_where=text(legacy),
            postgresql_where=text(legacy),
        ),
    )


# PostgreSQL uses JSONB; SQLite tests use JSON via dialect variant.
JsonDocument = JSONB().with_variant(JSON(), "sqlite")

# pgvector on PostgreSQL; JSON float arrays on SQLite (offline tests).
# Dimension must match DEFAULT_EMBEDDING_DIMENSION / migration 0008.
PolicyEmbeddingVector = Vector(DEFAULT_EMBEDDING_DIMENSION).with_variant(JSON(), "sqlite")

Money = Numeric(18, 4)
Quantity = Numeric(18, 4)
TaxRate = Numeric(8, 4)


class Vendor(TenantScoped, Base):
    """Supplier / vendor master record."""

    __tablename__ = "vendors"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tax_id", name="uq_vendors_tenant_tax_id"),
        Index("ix_vendors_tax_id", "tax_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    tax_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    purchase_orders: Mapped[list[PurchaseOrder]] = relationship(back_populates="vendor")
    invoices: Mapped[list[Invoice]] = relationship(back_populates="vendor")


class PurchaseOrder(TenantScoped, Base):
    """Purchase order header."""

    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "po_number", name="uq_purchase_orders_tenant_po_number"),
        Index("ix_purchase_orders_po_number", "po_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    po_number: Mapped[str] = mapped_column(String(64), nullable=False)
    vendor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("vendors.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=PurchaseOrderStatus.OPEN.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    vendor: Mapped[Vendor] = relationship(back_populates="purchase_orders")
    lines: Mapped[list[PurchaseOrderLine]] = relationship(
        back_populates="purchase_order",
        cascade="all, delete-orphan",
    )
    goods_receipts: Mapped[list[GoodsReceipt]] = relationship(back_populates="purchase_order")
    invoices: Mapped[list[Invoice]] = relationship(back_populates="purchase_order")


class PurchaseOrderLine(TenantScoped, Base):
    """Purchase order line item."""

    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        UniqueConstraint(
            "purchase_order_id",
            "line_number",
            name="uq_purchase_order_lines_po_line",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("purchase_orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Quantity, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(TaxRate, nullable=False, default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="lines")
    goods_receipt_lines: Mapped[list[GoodsReceiptLine]] = relationship(
        back_populates="purchase_order_line",
    )
    invoice_lines: Mapped[list[InvoiceLine]] = relationship(back_populates="purchase_order_line")


class GoodsReceipt(TenantScoped, Base):
    """Goods receipt note (GRN) header."""

    __tablename__ = "goods_receipts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "grn_number", name="uq_goods_receipts_tenant_grn_number"),
        Index("ix_goods_receipts_grn_number", "grn_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    grn_number: Mapped[str] = mapped_column(String(64), nullable=False)
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("purchase_orders.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    receipt_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=GoodsReceiptStatus.POSTED.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="goods_receipts")
    lines: Mapped[list[GoodsReceiptLine]] = relationship(
        back_populates="goods_receipt",
        cascade="all, delete-orphan",
    )


class GoodsReceiptLine(TenantScoped, Base):
    """Goods receipt line item."""

    __tablename__ = "goods_receipt_lines"
    __table_args__ = (
        UniqueConstraint(
            "goods_receipt_id",
            "line_number",
            name="uq_goods_receipt_lines_grn_line",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    goods_receipt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("goods_receipts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purchase_order_line_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("purchase_order_lines.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    received_quantity: Mapped[Decimal] = mapped_column(Quantity, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    goods_receipt: Mapped[GoodsReceipt] = relationship(back_populates="lines")
    purchase_order_line: Mapped[PurchaseOrderLine | None] = relationship(
        back_populates="goods_receipt_lines",
    )


class Invoice(TenantScoped, Base):
    """Vendor invoice header."""

    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "invoice_number", name="uq_invoices_tenant_invoice_number"),
        Index("ix_invoices_invoice_number", "invoice_number"),
        Index("ix_invoices_invoice_date", "invoice_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    invoice_number: Mapped[str] = mapped_column(String(64), nullable=False)
    vendor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("vendors.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("purchase_orders.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=InvoiceStatus.RECEIVED.value,
    )
    subtotal: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    tax_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    total_amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal("0"))
    # manual or promotion. NULL on rows written before this column existed.
    entry_origin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    vendor: Mapped[Vendor] = relationship(back_populates="invoices")
    purchase_order: Mapped[PurchaseOrder | None] = relationship(back_populates="invoices")
    lines: Mapped[list[InvoiceLine]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
    )


class InvoiceLine(TenantScoped, Base):
    """Vendor invoice line item."""

    __tablename__ = "invoice_lines"
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_number", name="uq_invoice_lines_invoice_line"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purchase_order_line_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("purchase_order_lines.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Quantity, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(TaxRate, nullable=False, default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    invoice: Mapped[Invoice] = relationship(back_populates="lines")
    purchase_order_line: Mapped[PurchaseOrderLine | None] = relationship(
        back_populates="invoice_lines",
    )


class ReconciliationException(TenantScoped, Base):
    """Exception raised by deterministic reconciliation, with preserved evidence."""

    __tablename__ = "reconciliation_exceptions"
    __table_args__ = (
        Index("ix_reconciliation_exceptions_status", "status"),
        *_scoped_key("reconciliation_exceptions", "fingerprint"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    exception_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ExceptionStatus.OPEN.value,
    )
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("purchase_orders.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    goods_receipt_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("goods_receipts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Additional document UUIDs beyond the typed FK references above.
    source_document_ids: Mapped[list[Any]] = mapped_column(
        JsonDocument,
        nullable=False,
        default=list,
    )
    evidence: Mapped[dict[str, Any]] = mapped_column(
        JsonDocument,
        nullable=False,
        default=dict,
    )
    # Stable identity for idempotent upserts across re-runs of the same facts.
    fingerprint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Null until a later reconciliation can defend a single-currency amount.
    financial_impact_amount: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    financial_impact_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    purchase_order: Mapped[PurchaseOrder | None] = relationship()
    goods_receipt: Mapped[GoodsReceipt | None] = relationship()
    invoice: Mapped[Invoice | None] = relationship()


class Document(TenantScoped, Base):
    """Uploaded file metadata. Binary content lives on the filesystem."""

    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_sha256", "sha256"),
        Index("ix_documents_document_type", "document_type"),
        Index("ix_documents_status", "status"),
        UniqueConstraint("tenant_id", "sha256", name="uq_documents_tenant_sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    document_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=DocumentType.UNKNOWN.value,
    )
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_extension: Mapped[str] = mapped_column(String(16), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    status: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=DocumentStatus.VALIDATED.value,
    )
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("purchase_orders.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    goods_receipt_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("goods_receipts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    vendor: Mapped[Vendor | None] = relationship()
    purchase_order: Mapped[PurchaseOrder | None] = relationship()
    goods_receipt: Mapped[GoodsReceipt | None] = relationship()
    invoice: Mapped[Invoice | None] = relationship()
    extraction_result: Mapped[DocumentExtractionResult | None] = relationship(
        back_populates="document",
        uselist=False,
    )
    review_tasks: Mapped[list[ReviewTask]] = relationship(back_populates="document")


class DocumentExtractionResult(TenantScoped, Base):
    """Persisted M4 understanding output — not authoritative financial truth.

    Structured candidates and evidence live in JSON so M4 can evolve without
    writing unvalidated values into PO/GRN/Invoice tables.
    """

    __tablename__ = "document_extraction_results"
    __table_args__ = (
        UniqueConstraint("document_id", name="uq_document_extraction_results_document_id"),
        Index("ix_document_extraction_results_outcome", "outcome"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    detected_type: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome: Mapped[str] = mapped_column(String(64), nullable=False)
    extractor_version: Mapped[str] = mapped_column(String(32), nullable=False, default="m4-1.0")
    raw_extraction: Mapped[dict[str, Any]] = mapped_column(
        JsonDocument,
        nullable=False,
        default=dict,
    )
    candidate: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    validation: Mapped[dict[str, Any]] = mapped_column(
        JsonDocument,
        nullable=False,
        default=dict,
    )
    evidence: Mapped[list[Any]] = mapped_column(JsonDocument, nullable=False, default=list)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    document: Mapped[Document] = relationship(back_populates="extraction_result")
    review_tasks: Mapped[list[ReviewTask]] = relationship(back_populates="extraction_result")
    llm_results: Mapped[list[LlmExtractionResult]] = relationship(
        back_populates="m4_extraction_result",
    )


class LlmExtractionResult(TenantScoped, Base):
    """Persisted M6 Gemini-assisted extraction — never overwrites M4.

    Gemini candidates are untrusted. Authoritative writes still require M5
    review + PromotionService.
    """

    __tablename__ = "llm_extraction_results"
    __table_args__ = (Index("ix_llm_extraction_results_invocation_status", "invocation_status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    m4_extraction_result_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("document_extraction_results.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="google")
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="m6-1.0")
    invocation_status: Mapped[str] = mapped_column(String(64), nullable=False)
    application_quality: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quality_reasons: Mapped[list[Any]] = mapped_column(JsonDocument, nullable=False, default=list)
    gate_reasons: Mapped[list[Any]] = mapped_column(JsonDocument, nullable=False, default=list)
    candidate: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    evidence: Mapped[list[Any]] = mapped_column(JsonDocument, nullable=False, default=list)
    validation: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False, default=dict)
    comparison: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    evidence_check: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    usage: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(
        JsonDocument,
        nullable=False,
        default=dict,
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    document: Mapped[Document] = relationship()
    m4_extraction_result: Mapped[DocumentExtractionResult | None] = relationship(
        back_populates="llm_results",
    )


class ReviewTask(TenantScoped, Base):
    """Human review queue item for an untrusted M4 extraction candidate.

    One active task per extraction result. Original extraction rows are never
    mutated; corrections live in ``reviewed_candidate`` and ``ReviewDecision``.
    """

    __tablename__ = "review_tasks"
    __table_args__ = (
        UniqueConstraint(
            "extraction_result_id",
            name="uq_review_tasks_extraction_result_id",
        ),
        Index("ix_review_tasks_status", "status"),
        Index("ix_review_tasks_priority", "priority"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    extraction_result_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("document_extraction_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ReviewStatus.PENDING.value,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ReviewPriority.MEDIUM.value,
    )
    assigned_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Working copy of the candidate after human corrections (M4 candidate untouched).
    reviewed_candidate: Mapped[dict[str, Any] | None] = mapped_column(
        JsonDocument,
        nullable=True,
    )
    promoted_entity_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    promoted_entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    promoted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    document: Mapped[Document] = relationship(back_populates="review_tasks")
    extraction_result: Mapped[DocumentExtractionResult] = relationship(
        back_populates="review_tasks",
    )
    decisions: Mapped[list[ReviewDecision]] = relationship(
        back_populates="review_task",
        cascade="all, delete-orphan",
        order_by="ReviewDecision.created_at",
    )


class ReviewDecision(TenantScoped, Base):
    """Immutable audit record of a human review action."""

    __tablename__ = "review_decisions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    review_task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("review_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ReviewAction.APPROVE.value,
    )
    field_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    original_value: Mapped[Any | None] = mapped_column(JsonDocument, nullable=True)
    corrected_value: Mapped[Any | None] = mapped_column(JsonDocument, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    evidence_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    review_task: Mapped[ReviewTask] = relationship(back_populates="decisions")


class PolicyDocument(TenantScoped, Base):
    """Logical policy identity in the M7 knowledge base (not procurement data)."""

    __tablename__ = "policy_documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_policy_documents_tenant_name"),
        Index("ix_policy_documents_name", "name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    versions: Mapped[list[PolicyVersion]] = relationship(
        back_populates="policy_document",
        cascade="all, delete-orphan",
        order_by="PolicyVersion.created_at",
    )


class PolicyVersion(TenantScoped, Base):
    """A specific version of a policy document with provenance metadata."""

    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint(
            "policy_document_id",
            "version_label",
            name="uq_policy_versions_document_version_label",
        ),
        Index("ix_policy_versions_status", "status"),
        Index("ix_policy_versions_effective_from", "effective_from"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    policy_document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("policy_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_label: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=PolicyVersionStatus.DRAFT.value,
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_reference: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    policy_document: Mapped[PolicyDocument] = relationship(back_populates="versions")
    chunks: Mapped[list[PolicyChunk]] = relationship(
        back_populates="policy_version",
        cascade="all, delete-orphan",
        order_by="PolicyChunk.chunk_index",
    )


class PolicyChunk(TenantScoped, Base):
    """Retrievable policy section with citation provenance.

    ``content`` is the source of truth. ``embedding`` is derived data and may be
    null until M7.3 embedding runs; staleness is detected via
    ``embedding_content_hash`` / ``embedding_model``.
    """

    __tablename__ = "policy_chunks"
    __table_args__ = (
        UniqueConstraint(
            "policy_version_id",
            "chunk_index",
            name="uq_policy_chunks_version_chunk_index",
        ),
        Index("ix_policy_chunks_section_id", "section_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    policy_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("policy_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    section_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    section_title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # M7.3 derived embedding (nullable until embedded).
    embedding: Mapped[list[float] | None] = mapped_column(
        PolicyEmbeddingVector,
        nullable=True,
    )
    embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    embedding_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embedded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    policy_version: Mapped[PolicyVersion] = relationship(back_populates="chunks")


class PolicyGroundingResult(TenantScoped, Base):
    """AI-derived policy explanation audit row (M7.4).

    Never authoritative financial truth. Does not overwrite reconciliation exceptions.
    """

    __tablename__ = "policy_grounding_results"
    __table_args__ = (
        Index("ix_policy_grounding_results_exception_id", "reconciliation_exception_id"),
        Index("ix_policy_grounding_results_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reconciliation_exception_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reconciliation_exceptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    conclusion: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    policy_support: Mapped[str] = mapped_column(Text, nullable=False, default="")
    limitations: Mapped[str] = mapped_column(Text, nullable=False, default="")
    citations: Mapped[list[Any]] = mapped_column(JsonDocument, nullable=False, default=list)
    retrieved_chunk_ids: Mapped[list[Any]] = mapped_column(
        JsonDocument, nullable=False, default=list
    )
    retrieval_query: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(
        JsonDocument, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ResolutionPlan(TenantScoped, Base):
    """Agent-proposed resolution plan for a reconciliation exception (M8).

    Plans never mutate financial records. They only orchestrate validated
    workflow actions subject to guardrails and human approval.
    """

    __tablename__ = "resolution_plans"
    __table_args__ = (
        Index("ix_resolution_plans_exception_id", "reconciliation_exception_id"),
        Index("ix_resolution_plans_status", "status"),
        UniqueConstraint(
            "tenant_id", "planning_key", name="uq_resolution_plans_tenant_planning_key"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reconciliation_exception_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        # RESTRICT: deleting an exception must not silently destroy the audit trail.
        ForeignKey("reconciliation_exceptions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ResolutionPlanStatus.PROPOSED.value,
    )
    reasoning_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    policy_grounding_result_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("policy_grounding_results.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    proposed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # M8.3 planner observability / idempotency
    planning_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    planner_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(
        JsonDocument,
        nullable=False,
        default=dict,
    )
    planning_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    limitations: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    proposed_actions: Mapped[list[ProposedAction]] = relationship(
        back_populates="resolution_plan",
        cascade="all, delete-orphan",
        order_by="ProposedAction.action_order",
    )


class ResolutionPlanningAttempt(TenantScoped, Base):
    """Audit row for an M8.3 AI planning attempt (success or failure).

    Failed attempts must not leave ProposedAction rows. Successful attempts
    may link to the created ``ResolutionPlan``.
    """

    __tablename__ = "resolution_planning_attempts"
    __table_args__ = (
        Index("ix_resolution_planning_attempts_exception_id", "reconciliation_exception_id"),
        Index("ix_resolution_planning_attempts_planning_key", "planning_key"),
        Index("ix_resolution_planning_attempts_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reconciliation_exception_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reconciliation_exceptions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    planning_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    resolution_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("resolution_plans.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    policy_grounding_result_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("policy_grounding_results.id", ondelete="SET NULL"),
        nullable=True,
    )
    planner_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(
        JsonDocument,
        nullable=False,
        default=dict,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ProposedAction(TenantScoped, Base):
    """One concrete workflow action within a ResolutionPlan."""

    __tablename__ = "proposed_actions"
    __table_args__ = (
        UniqueConstraint(
            "resolution_plan_id",
            "action_order",
            name="uq_proposed_actions_plan_order",
        ),
        Index("ix_proposed_actions_plan_id", "resolution_plan_id"),
        Index("ix_proposed_actions_status", "status"),
        Index("ix_proposed_actions_action_type", "action_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    resolution_plan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("resolution_plans.id", ondelete="CASCADE"),
        nullable=False,
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    action_order: Mapped[int] = mapped_column(Integer, nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False, default=dict)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    approved_parameters_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ProposedActionStatus.PENDING.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    resolution_plan: Mapped[ResolutionPlan] = relationship(back_populates="proposed_actions")
    approvals: Mapped[list[ActionApproval]] = relationship(
        back_populates="proposed_action",
        cascade="all, delete-orphan",
        order_by="ActionApproval.created_at",
    )
    executions: Mapped[list[ActionExecution]] = relationship(
        back_populates="proposed_action",
        cascade="all, delete-orphan",
        order_by="ActionExecution.started_at",
    )


class ActionApproval(TenantScoped, Base):
    """Immutable human authorization decision for a ProposedAction.

    Historical decisions are never overwritten — append a new row instead.
    Optional ``idempotency_key`` deduplicates safe retries of the same decision.
    """

    __tablename__ = "action_approvals"
    __table_args__ = (
        Index("ix_action_approvals_proposed_action_id", "proposed_action_id"),
        *_scoped_key("action_approvals", "idempotency_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    proposed_action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("proposed_actions.id", ondelete="CASCADE"),
        nullable=False,
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    proposed_action: Mapped[ProposedAction] = relationship(back_populates="approvals")


class ActionExecution(TenantScoped, Base):
    """Execution attempt/result for a ProposedAction.

    ``idempotency_key`` is unique inside one tenant. Rows with no tenant keep the
    older global uniqueness rule so a retry still cannot double-execute.
    """

    __tablename__ = "action_executions"
    __table_args__ = (
        *_scoped_key("action_executions", "idempotency_key"),
        Index("ix_action_executions_proposed_action_id", "proposed_action_id"),
        Index("ix_action_executions_status", "execution_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    proposed_action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("proposed_actions.id", ondelete="CASCADE"),
        nullable=False,
    )
    execution_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ExecutionStatus.PENDING.value,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    proposed_action: Mapped[ProposedAction] = relationship(back_populates="executions")


class ResolutionAuditEvent(TenantScoped, Base):
    """Append-only resolution lifecycle audit event (M8.6).

    Rows are never updated or deleted by application services.
    """

    __tablename__ = "resolution_audit_events"
    __table_args__ = (
        Index("ix_resolution_audit_events_plan_id", "resolution_plan_id"),
        Index("ix_resolution_audit_events_action_id", "proposed_action_id"),
        Index("ix_resolution_audit_events_execution_id", "action_execution_id"),
        Index("ix_resolution_audit_events_event_type", "event_type"),
        Index("ix_resolution_audit_events_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    resolution_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("resolution_plans.id", ondelete="CASCADE"),
        nullable=True,
    )
    proposed_action_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("proposed_actions.id", ondelete="SET NULL"),
        nullable=True,
    )
    action_execution_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("action_executions.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    event_data: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class AnomalySignalRecord(TenantScoped, Base):
    """Persisted deterministic anomaly signal (M9.1).

    Signals are explainable risk indicators — not fraud determinations.
    Deduplicated by unique fingerprint.
    """

    __tablename__ = "anomaly_signals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "fingerprint", name="uq_anomaly_signals_tenant_fingerprint"),
        Index("ix_anomaly_signals_vendor_id", "vendor_id"),
        Index("ix_anomaly_signals_invoice_id", "invoice_id"),
        Index("ix_anomaly_signals_purchase_order_id", "purchase_order_id"),
        Index("ix_anomaly_signals_anomaly_type", "anomaly_type"),
        Index("ix_anomaly_signals_severity", "severity"),
        Index("ix_anomaly_signals_detected_at", "detected_at"),
        Index(
            "ix_anomaly_signals_detected_at_id",
            "detected_at",
            "id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    anomaly_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False)
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
    )
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("purchase_orders.id", ondelete="SET NULL"),
        nullable=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )
    grn_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("goods_receipts.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False, default=dict)
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class AnomalyScanJob(TenantScoped, Base):
    """Bounded, resumable anomaly batch scan job (M9.2).

    Checkpoint stores the last successfully processed entity cursor.
    Signals created before failure/cancel are retained.
    """

    __tablename__ = "anomaly_scan_jobs"
    __table_args__ = (
        Index("ix_anomaly_scan_jobs_status", "status"),
        Index("ix_anomaly_scan_jobs_scan_type", "scan_type"),
        Index("ix_anomaly_scan_jobs_requested_at", "requested_at"),
        UniqueConstraint(
            "tenant_id",
            "scan_type",
            "scan_key",
            name="uq_anomaly_scan_jobs_tenant_type_key",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    scan_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    # Optional idempotency key; NULL means always create a new job.
    # Unique with scan_type when provided (SQLite/Postgres treat NULLs as distinct).
    scan_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Deterministic cursor: last processed entity id (optionally phase-prefixed for FULL).
    last_cursor: Mapped[str | None] = mapped_column(String(128), nullable=True)
    processed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    anomaly_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class RiskProfileRecord(TenantScoped, Base):
    """Immutable persisted risk profile (M9.3).

    Deterministic aggregation of anomaly signals — not a fraud determination.
    Historical rows are never overwritten; identical fingerprints are reused.
    """

    __tablename__ = "risk_profiles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "fingerprint", name="uq_risk_profiles_tenant_fingerprint"),
        UniqueConstraint(
            "tenant_id",
            "entity_type",
            "entity_id",
            "score_version",
            "as_of",
            name="uq_risk_profiles_tenant_entity_version_as_of",
        ),
        Index("ix_risk_profiles_entity", "entity_type", "entity_id"),
        Index("ix_risk_profiles_score_version", "score_version"),
        Index("ix_risk_profiles_calculated_at", "calculated_at"),
        Index("ix_risk_profiles_risk_band", "risk_band"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    risk_band: Mapped[str] = mapped_column(String(32), nullable=False)
    score_version: Mapped[str] = mapped_column(String(64), nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    signal_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    breakdown: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False, default=dict)
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ExceptionReviewRoute(TenantScoped, Base):
    """Exception-scoped human-review routing record (M8.2 ROUTE_TO_REVIEW).

    Distinct from M5 ``ReviewTask`` (which requires document + extraction).
    Optionally links to an M5 task when those IDs are supplied.
    """

    __tablename__ = "exception_review_routes"
    __table_args__ = (
        UniqueConstraint(
            "proposed_action_id",
            name="uq_exception_review_routes_proposed_action_id",
        ),
        Index("ix_exception_review_routes_exception_id", "reconciliation_exception_id"),
        Index("ix_exception_review_routes_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reconciliation_exception_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reconciliation_exceptions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    proposed_action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("proposed_actions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    review_queue: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    assigned_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    review_task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("review_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ExceptionReviewRouteStatus.PENDING.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class VendorClarificationRequest(TenantScoped, Base):
    """Durable vendor clarification request (no email/external send in M8.2)."""

    __tablename__ = "vendor_clarification_requests"
    __table_args__ = (
        UniqueConstraint(
            "proposed_action_id",
            name="uq_vendor_clarification_requests_proposed_action_id",
        ),
        Index(
            "ix_vendor_clarification_requests_exception_id",
            "reconciliation_exception_id",
        ),
        Index("ix_vendor_clarification_requests_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reconciliation_exception_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reconciliation_exceptions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    proposed_action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("proposed_actions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    vendor_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    fields: Mapped[list[Any]] = mapped_column(JsonDocument, nullable=False, default=list)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=WorkflowRequestStatus.PENDING.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class MissingDocumentRequest(TenantScoped, Base):
    """Durable missing-document workflow request (no external contact in M8.2)."""

    __tablename__ = "missing_document_requests"
    __table_args__ = (
        UniqueConstraint(
            "proposed_action_id",
            name="uq_missing_document_requests_proposed_action_id",
        ),
        Index("ix_missing_document_requests_exception_id", "reconciliation_exception_id"),
        Index("ix_missing_document_requests_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reconciliation_exception_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reconciliation_exceptions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    proposed_action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("proposed_actions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    vendor_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=WorkflowRequestStatus.PENDING.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ManagerEscalation(TenantScoped, Base):
    """Durable manager escalation record (no notification send in M8.2)."""

    __tablename__ = "manager_escalations"
    __table_args__ = (
        UniqueConstraint(
            "proposed_action_id",
            name="uq_manager_escalations_proposed_action_id",
        ),
        Index("ix_manager_escalations_exception_id", "reconciliation_exception_id"),
        Index("ix_manager_escalations_status", "status"),
        Index("ix_manager_escalations_priority", "priority"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reconciliation_exception_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reconciliation_exceptions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    proposed_action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("proposed_actions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=EscalationPriority.MEDIUM.value,
    )
    destination: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=EscalationStatus.OPEN.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class Tenant(Base):
    """Organization boundary. Business rows reference this id."""

    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class User(Base):
    """Login identity. Authority comes from membership, not from this row alone."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Membership(Base):
    """One user's role inside one tenant."""

    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "tenant_id", name="uq_memberships_user_tenant"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenants.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UserSession(Base):
    """Server-side session. The cookie stores only an unguessable token."""

    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenants.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LoginAttempt(Base):
    """Failed login counter. Stores a hash of the email, not the password."""

    __tablename__ = "login_attempts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ProcessingJob(TenantScoped, Base):
    """Durable background work. A queued row is the only acceptance signal."""

    __tablename__ = "processing_jobs"
    __table_args__ = (
        Index("ix_processing_jobs_claim", "status", "run_after"),
        Index("ix_processing_jobs_resource", "resource_type", "resource_id"),
        Index(
            "uq_processing_jobs_one_active",
            "tenant_id",
            "idempotency_key",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running', 'retry_scheduled')"),
            postgresql_where=text("status IN ('queued', 'running', 'retry_scheduled')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    leased_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    leased_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(180), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class IdentityAuditEvent(TenantScoped, Base):
    """Account administration records. Historical rows keep a null actor."""

    __tablename__ = "identity_audit_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class WorkerHeartbeat(Base):
    """Last successful queue poll for one worker process."""

    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_poll_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


install_tenant_filter()


# Re-export enum names for callers that want ORM + domain enums together.
__all__ = [
    "Vendor",
    "PurchaseOrder",
    "PurchaseOrderLine",
    "GoodsReceipt",
    "GoodsReceiptLine",
    "Invoice",
    "InvoiceLine",
    "ReconciliationException",
    "Document",
    "DocumentExtractionResult",
    "LlmExtractionResult",
    "ReviewTask",
    "ReviewDecision",
    "PolicyDocument",
    "PolicyVersion",
    "PolicyChunk",
    "PolicyGroundingResult",
    "ResolutionPlan",
    "ResolutionPlanningAttempt",
    "ProposedAction",
    "ActionApproval",
    "ActionExecution",
    "ResolutionAuditEvent",
    "ExceptionReviewRoute",
    "VendorClarificationRequest",
    "MissingDocumentRequest",
    "ManagerEscalation",
    "ActionType",
    "ApprovalDecision",
    "DocumentStatus",
    "DocumentType",
    "EscalationPriority",
    "EscalationStatus",
    "ExceptionReviewRouteStatus",
    "ExceptionSeverity",
    "ExceptionStatus",
    "ExceptionType",
    "ExecutionStatus",
    "GoodsReceiptStatus",
    "InvoiceStatus",
    "PurchaseOrderStatus",
    "PolicyVersionStatus",
    "ProposedActionStatus",
    "ResolutionPlanStatus",
    "ReviewAction",
    "ReviewPriority",
    "ReviewStatus",
    "WorkflowRequestStatus",
]
