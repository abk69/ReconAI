"""Nullable exception financial impact and an invoice-date index.

Revision ID: 0022_executive_analytics
Revises: 0021_foundation_readiness
Create Date: 2026-10-29

Existing exception rows keep a null impact. This migration does not calculate
historical amounts and does not delete or merge rows.

Downgrade drops the two new columns and the invoice-date index. Exception rows
remain. Impact values stored after this upgrade are discarded by that drop, so
do not downgrade a database whose calculated impacts must be kept.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_executive_analytics"
down_revision: str | Sequence[str] | None = "0021_foundation_readiness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "reconciliation_exceptions",
        sa.Column("financial_impact_amount", sa.Numeric(18, 4), nullable=True),
    )
    op.add_column(
        "reconciliation_exceptions",
        sa.Column("financial_impact_currency", sa.String(length=3), nullable=True),
    )
    op.create_index("ix_invoices_invoice_date", "invoices", ["invoice_date"])


def downgrade() -> None:
    op.drop_index("ix_invoices_invoice_date", table_name="invoices")
    op.drop_column("reconciliation_exceptions", "financial_impact_currency")
    op.drop_column("reconciliation_exceptions", "financial_impact_amount")
