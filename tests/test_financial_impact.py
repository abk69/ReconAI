"""Financial impact stored by deterministic reconciliation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from alembic import command
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    Invoice,
    InvoiceLine,
    PurchaseOrder,
    PurchaseOrderLine,
    ReconciliationException,
    Vendor,
)
from app.domain.enums import (
    ExceptionType,
    GoodsReceiptStatus,
    InvoiceStatus,
    PurchaseOrderStatus,
)
from app.reconciliation.impact import (
    price_impact,
    quantity_impact,
    shared_currency,
    tax_impact,
)
from app.services.reconciliation_service import ReconciliationService
from tests.conftest import assert_table_exists


def _money(value: str) -> Decimal:
    return Decimal(value)


def test_price_quantity_and_tax_formulas_reject_incomplete_inputs() -> None:
    amount, currency = price_impact(
        expected_unit_price=_money("100"),
        billed_unit_price=_money("110"),
        invoiced_quantity=_money("4"),
        purchase_order_currency="USD",
        invoice_currency="USD",
    )
    assert amount == _money("40.0000")
    assert currency == "USD"

    amount, currency = quantity_impact(
        left_quantity=_money("12"),
        right_quantity=_money("10"),
        po_unit_price=_money("25"),
        purchase_order_currency="INR",
        invoice_currency="INR",
    )
    assert amount == _money("50.0000")
    assert currency == "INR"

    amount, currency = tax_impact(
        expected_rate=_money("0.10"),
        actual_rate=_money("0.18"),
        invoiced_quantity=_money("2"),
        po_unit_price=_money("100"),
        purchase_order_currency="USD",
        invoice_currency="USD",
    )
    assert amount == _money("16.0000")
    assert currency == "USD"

    assert price_impact(
        expected_unit_price=_money("100"),
        billed_unit_price=_money("110"),
        invoiced_quantity=None,
        purchase_order_currency="USD",
        invoice_currency="USD",
    ) == (None, None)
    assert price_impact(
        expected_unit_price=_money("100"),
        billed_unit_price=_money("110"),
        invoiced_quantity=_money("4"),
        purchase_order_currency="USD",
        invoice_currency="EUR",
    ) == (None, None)
    assert price_impact(
        expected_unit_price=_money("100"),
        billed_unit_price=_money("110"),
        invoiced_quantity=_money("4"),
        purchase_order_currency="",
        invoice_currency="USD",
    ) == (None, None)
    assert quantity_impact(
        left_quantity=_money("-1"),
        right_quantity=_money("2"),
        po_unit_price=_money("10"),
        purchase_order_currency="USD",
        invoice_currency="USD",
    ) == (None, None)


def test_shared_currency_is_case_sensitive_and_does_not_rewrite_codes() -> None:
    assert shared_currency(" USD ", "USD") == "USD"
    assert shared_currency("usd", "usd") == "usd"
    assert shared_currency("usd", "USD") is None
    assert shared_currency("US$", "USD") is None


def _seed(
    session: Session,
    *,
    invoice_number: str,
    ordered: str = "4",
    received: str = "4",
    invoiced: str = "4",
    po_price: str = "100",
    invoice_price: str = "110",
    po_tax: str = "0",
    invoice_tax: str = "0",
    po_currency: str = "USD",
    invoice_currency: str = "USD",
    with_grn: bool = True,
) -> tuple[PurchaseOrder, Invoice]:
    vendor = Vendor(name=f"Vendor {invoice_number}")
    session.add(vendor)
    session.flush()
    po = PurchaseOrder(
        po_number=f"PO-{invoice_number}",
        vendor_id=vendor.id,
        order_date=date(2026, 9, 1),
        currency=po_currency,
        status=PurchaseOrderStatus.OPEN.value,
    )
    session.add(po)
    session.flush()
    po_line = PurchaseOrderLine(
        purchase_order_id=po.id,
        line_number=1,
        description="Widget",
        quantity=_money(ordered),
        unit_price=_money(po_price),
        tax_rate=_money(po_tax),
    )
    session.add(po_line)
    session.flush()
    if with_grn:
        grn = GoodsReceipt(
            grn_number=f"GRN-{invoice_number}",
            purchase_order_id=po.id,
            receipt_date=date(2026, 9, 2),
            status=GoodsReceiptStatus.POSTED.value,
        )
        session.add(grn)
        session.flush()
        session.add(
            GoodsReceiptLine(
                goods_receipt_id=grn.id,
                purchase_order_line_id=po_line.id,
                line_number=1,
                received_quantity=_money(received),
            )
        )
    invoice = Invoice(
        invoice_number=invoice_number,
        vendor_id=vendor.id,
        purchase_order_id=po.id,
        invoice_date=date(2026, 9, 3),
        currency=invoice_currency,
        status=InvoiceStatus.RECEIVED.value,
        subtotal=_money("1"),
        tax_amount=_money("0"),
        total_amount=_money("1"),
    )
    session.add(invoice)
    session.flush()
    session.add(
        InvoiceLine(
            invoice_id=invoice.id,
            purchase_order_line_id=po_line.id,
            line_number=1,
            description="Widget",
            quantity=_money(invoiced),
            unit_price=_money(invoice_price),
            tax_rate=_money(invoice_tax),
        )
    )
    session.commit()
    return po, invoice


def _typed(session: Session, exception_type: ExceptionType) -> list[ReconciliationException]:
    return list(
        session.scalars(
            select(ReconciliationException).where(
                ReconciliationException.exception_type == exception_type.value
            )
        ).all()
    )


def test_reconciliation_persists_price_quantity_and_tax_impact(db_session: Session) -> None:
    _, price_invoice = _seed(db_session, invoice_number="PRICE-1")
    ReconciliationService(db_session).run(invoice_id=price_invoice.id, persist=True)
    price_rows = _typed(db_session, ExceptionType.PRICE_MISMATCH)
    assert len(price_rows) == 1
    assert price_rows[0].financial_impact_amount == _money("40.0000")
    assert price_rows[0].financial_impact_currency == "USD"

    _, qty_invoice = _seed(
        db_session,
        invoice_number="QTY-1",
        ordered="10",
        received="10",
        invoiced="12",
        po_price="25",
        invoice_price="25",
        po_currency="INR",
        invoice_currency="INR",
    )
    ReconciliationService(db_session).run(invoice_id=qty_invoice.id, persist=True)
    quantity_rows = _typed(db_session, ExceptionType.QUANTITY_MISMATCH)
    assert quantity_rows
    assert {row.financial_impact_amount for row in quantity_rows} == {_money("50.0000")}
    assert {row.financial_impact_currency for row in quantity_rows} == {"INR"}

    _, tax_invoice = _seed(
        db_session,
        invoice_number="TAX-1",
        ordered="2",
        received="2",
        invoiced="2",
        po_price="100",
        invoice_price="100",
        po_tax="0.10",
        invoice_tax="0.18",
    )
    ReconciliationService(db_session).run(invoice_id=tax_invoice.id, persist=True)
    tax_rows = _typed(db_session, ExceptionType.TAX_MISMATCH)
    assert len(tax_rows) == 1
    assert tax_rows[0].financial_impact_amount == _money("16.0000")
    assert tax_rows[0].financial_impact_currency == "USD"


def test_currency_mismatch_and_missing_document_stay_null(db_session: Session) -> None:
    _, invoice = _seed(db_session, invoice_number="CUR-1", invoice_currency="EUR")
    result = ReconciliationService(db_session).run(invoice_id=invoice.id, persist=True)
    assert any(item.exception_type is ExceptionType.PRICE_MISMATCH for item in result.exceptions)
    stored = _typed(db_session, ExceptionType.PRICE_MISMATCH)
    assert stored[0].financial_impact_amount is None
    assert stored[0].financial_impact_currency is None

    _, missing = _seed(db_session, invoice_number="MISS-1", with_grn=False, invoice_price="100")
    ReconciliationService(db_session).run(invoice_id=missing.id, persist=True)
    missing_rows = _typed(db_session, ExceptionType.MISSING_DOCUMENT)
    assert missing_rows
    assert all(row.financial_impact_amount is None for row in missing_rows)
    assert all(row.financial_impact_currency is None for row in missing_rows)


def test_repeat_updates_impact_and_historical_rows_stay_null(db_session: Session) -> None:
    _, invoice = _seed(db_session, invoice_number="REPEAT-1")
    historical = ReconciliationException(
        exception_type=ExceptionType.OTHER.value,
        severity="LOW",
        message="Recorded before impact existed.",
        status="OPEN",
        fingerprint="historical-null",
        evidence={},
        source_document_ids=[],
    )
    db_session.add(historical)
    db_session.commit()

    service = ReconciliationService(db_session)
    service.run(invoice_id=invoice.id, persist=True)
    first = _typed(db_session, ExceptionType.PRICE_MISMATCH)[0]
    assert first.financial_impact_amount == _money("40.0000")
    first_id = first.id
    service.run(invoice_id=invoice.id, persist=True)
    again = db_session.get(ReconciliationException, first_id)
    assert again is not None
    assert again.financial_impact_amount == _money("40.0000")
    assert (
        db_session.scalar(
            select(ReconciliationException).where(
                ReconciliationException.fingerprint == "historical-null"
            )
        ).financial_impact_amount
        is None
    )

    line = db_session.scalars(
        select(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id)
    ).one()
    line.unit_price = _money("130")
    db_session.commit()
    service.run(invoice_id=invoice.id, persist=True)
    updated = db_session.get(ReconciliationException, first_id)
    assert updated is not None
    assert updated.financial_impact_amount == _money("120.0000")

    invoice.currency = "EUR"
    db_session.commit()
    service.run(invoice_id=invoice.id, persist=True)
    cleared = db_session.get(ReconciliationException, first_id)
    assert cleared is not None
    assert cleared.financial_impact_amount is None
    assert cleared.financial_impact_currency is None
    kept = db_session.scalar(
        select(ReconciliationException).where(
            ReconciliationException.fingerprint == "historical-null"
        )
    )
    assert kept is not None
    assert kept.financial_impact_amount is None


def test_sibling_invoices_are_matched_separately(db_session: Session) -> None:
    _, first = _seed(
        db_session,
        invoice_number="SIB-1",
        ordered="10",
        received="10",
        invoiced="10",
        po_price="20",
        invoice_price="20",
    )
    vendor_id = first.vendor_id
    po_id = first.purchase_order_id
    po_line = db_session.scalars(
        select(PurchaseOrderLine).where(PurchaseOrderLine.purchase_order_id == po_id)
    ).one()
    second = Invoice(
        invoice_number="SIB-2",
        vendor_id=vendor_id,
        purchase_order_id=po_id,
        invoice_date=date(2026, 9, 4),
        currency="USD",
        status=InvoiceStatus.RECEIVED.value,
        subtotal=_money("80"),
        tax_amount=_money("0"),
        total_amount=_money("80"),
    )
    db_session.add(second)
    db_session.flush()
    db_session.add(
        InvoiceLine(
            invoice_id=second.id,
            purchase_order_line_id=po_line.id,
            line_number=1,
            description="Widget",
            quantity=_money("4"),
            unit_price=_money("20"),
            tax_rate=_money("0"),
        )
    )
    db_session.commit()
    service = ReconciliationService(db_session)
    first_run = service.run(invoice_id=first.id, persist=True)
    second_run = service.run(invoice_id=second.id, persist=True)
    assert first_run.summary.total_invoiced_quantity == _money("10")
    assert second_run.summary.total_invoiced_quantity == _money("4")
    assert ExceptionType.QUANTITY_MISMATCH not in {
        item.exception_type for item in first_run.exceptions
    }
    assert ExceptionType.QUANTITY_MISMATCH not in {
        item.exception_type for item in second_run.exceptions
    }


def test_migration_adds_nullable_impact_and_downgrade_keeps_rows(
    migrated_engine: Engine,
    alembic_config,
) -> None:
    assert_table_exists(migrated_engine, "reconciliation_exceptions")
    reflected = inspect(migrated_engine).get_columns("reconciliation_exceptions")
    columns = {column["name"]: column for column in reflected}
    assert columns["financial_impact_amount"]["nullable"] is True
    assert columns["financial_impact_currency"]["nullable"] is True
    indexes = {index["name"] for index in inspect(migrated_engine).get_indexes("invoices")}
    assert "ix_invoices_invoice_date" in indexes
    with migrated_engine.connect() as connection:
        revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    assert revision == "0022_executive_analytics"
    migrated_engine.dispose()

    command.downgrade(alembic_config, "0021_foundation_readiness")
    url = alembic_config.get_main_option("sqlalchemy.url")
    assert url is not None
    checked = create_engine(url)
    try:
        reflected = inspect(checked).get_columns("reconciliation_exceptions")
        names = {column["name"] for column in reflected}
        assert "financial_impact_amount" not in names
        assert "id" in names
        with checked.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert revision == "0021_foundation_readiness"
    finally:
        checked.dispose()
