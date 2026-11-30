"""Tenant-scoped uniqueness, actor identity, and manual invoice provenance.

Revision ID: 0021_foundation_readiness
Revises: 0020_worker_heartbeats
Create Date: 2026-10-28

Historical actor columns stay NULL. This migration does not invent reviewers,
merge rows, or delete duplicates. It refuses to add a uniqueness rule when
the existing rows already conflict inside one tenant.

Downgrade restores the previous global uniqueness rules. That step fails,
without deleting rows, when two tenants already share a fingerprint or an
idempotency key.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_foundation_readiness"
down_revision: str | Sequence[str] | None = "0020_worker_heartbeats"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTIVE_JOB = "status IN ('queued', 'running', 'retry_scheduled')"


def _require_no_duplicates(sql: str, message: str) -> None:
    rows = op.get_bind().execute(sa.text(sql)).fetchall()
    if rows:
        raise RuntimeError(message)


def _scoped_indexes(table: str, column: str) -> None:
    assigned = f"tenant_id IS NOT NULL AND {column} IS NOT NULL"
    legacy = f"tenant_id IS NULL AND {column} IS NOT NULL"
    op.create_index(
        f"uq_{table}_tenant_{column}",
        table,
        ["tenant_id", column],
        unique=True,
        sqlite_where=sa.text(assigned),
        postgresql_where=sa.text(assigned),
    )
    op.create_index(
        f"uq_{table}_legacy_{column}",
        table,
        [column],
        unique=True,
        sqlite_where=sa.text(legacy),
        postgresql_where=sa.text(legacy),
    )


def _drop_scoped_indexes(table: str, column: str) -> None:
    op.drop_index(f"uq_{table}_tenant_{column}", table_name=table)
    op.drop_index(f"uq_{table}_legacy_{column}", table_name=table)


def upgrade() -> None:
    _require_no_duplicates(
        """
        SELECT tenant_id, fingerprint
        FROM reconciliation_exceptions
        WHERE fingerprint IS NOT NULL
        GROUP BY tenant_id, fingerprint
        HAVING COUNT(*) > 1
        """,
        "Cannot scope exception fingerprints: duplicate fingerprint inside one tenant.",
    )
    _require_no_duplicates(
        """
        SELECT tenant_id, idempotency_key
        FROM action_approvals
        WHERE idempotency_key IS NOT NULL
        GROUP BY tenant_id, idempotency_key
        HAVING COUNT(*) > 1
        """,
        "Cannot scope approval idempotency keys: duplicate key inside one tenant.",
    )
    _require_no_duplicates(
        """
        SELECT tenant_id, idempotency_key
        FROM action_executions
        GROUP BY tenant_id, idempotency_key
        HAVING COUNT(*) > 1
        """,
        "Cannot scope execution idempotency keys: duplicate key inside one tenant.",
    )
    _require_no_duplicates(
        f"""
        SELECT tenant_id, idempotency_key
        FROM processing_jobs
        WHERE {_ACTIVE_JOB}
        GROUP BY tenant_id, idempotency_key
        HAVING COUNT(*) > 1
        """,
        "Cannot add the active-job rule: two active jobs already share an idempotency key.",
    )

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    exception_indexes = {
        item["name"] for item in inspector.get_indexes("reconciliation_exceptions")
    }
    with op.batch_alter_table("reconciliation_exceptions") as batch:
        if "ix_reconciliation_exceptions_fingerprint" in exception_indexes:
            batch.drop_index("ix_reconciliation_exceptions_fingerprint")
    _scoped_indexes("reconciliation_exceptions", "fingerprint")

    with op.batch_alter_table("action_approvals") as batch:
        batch.drop_constraint("uq_action_approvals_idempotency_key", type_="unique")
        batch.add_column(sa.Column("actor_user_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_action_approvals_actor_user_id",
            "users",
            ["actor_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
    _scoped_indexes("action_approvals", "idempotency_key")

    with op.batch_alter_table("action_executions") as batch:
        batch.drop_constraint("uq_action_executions_idempotency_key", type_="unique")
        batch.add_column(sa.Column("actor_user_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_action_executions_actor_user_id",
            "users",
            ["actor_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
    _scoped_indexes("action_executions", "idempotency_key")

    with op.batch_alter_table("review_decisions") as batch:
        batch.add_column(sa.Column("actor_user_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_review_decisions_actor_user_id",
            "users",
            ["actor_user_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("invoices") as batch:
        batch.add_column(sa.Column("entry_origin", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("created_by_user_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_invoices_created_by_user_id",
            "users",
            ["created_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_index(
        "uq_processing_jobs_one_active",
        "processing_jobs",
        ["tenant_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text(_ACTIVE_JOB),
        postgresql_where=sa.text(_ACTIVE_JOB),
    )

    op.create_table(
        "identity_audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "actor_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column(
            "target_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_identity_audit_events_tenant_id",
        "identity_audit_events",
        ["tenant_id"],
    )


def downgrade() -> None:
    _require_no_duplicates(
        """
        SELECT fingerprint
        FROM reconciliation_exceptions
        WHERE fingerprint IS NOT NULL
        GROUP BY fingerprint
        HAVING COUNT(*) > 1
        """,
        "Downgrade refused: the same exception fingerprint exists more than once. "
        "No rows were deleted.",
    )
    _require_no_duplicates(
        """
        SELECT idempotency_key
        FROM action_approvals
        WHERE idempotency_key IS NOT NULL
        GROUP BY idempotency_key
        HAVING COUNT(*) > 1
        """,
        "Downgrade refused: the same approval idempotency key exists more than once. "
        "No rows were deleted.",
    )
    _require_no_duplicates(
        """
        SELECT idempotency_key
        FROM action_executions
        GROUP BY idempotency_key
        HAVING COUNT(*) > 1
        """,
        "Downgrade refused: the same execution idempotency key exists more than once. "
        "No rows were deleted.",
    )

    op.drop_index("ix_identity_audit_events_tenant_id", table_name="identity_audit_events")
    op.drop_table("identity_audit_events")
    op.drop_index("uq_processing_jobs_one_active", table_name="processing_jobs")

    with op.batch_alter_table("invoices") as batch:
        batch.drop_constraint("fk_invoices_created_by_user_id", type_="foreignkey")
        batch.drop_column("created_by_user_id")
        batch.drop_column("entry_origin")

    with op.batch_alter_table("review_decisions") as batch:
        batch.drop_constraint("fk_review_decisions_actor_user_id", type_="foreignkey")
        batch.drop_column("actor_user_id")

    with op.batch_alter_table("action_executions") as batch:
        batch.drop_constraint("fk_action_executions_actor_user_id", type_="foreignkey")
        batch.drop_column("actor_user_id")
    _drop_scoped_indexes("action_executions", "idempotency_key")
    with op.batch_alter_table("action_executions") as batch:
        batch.create_unique_constraint("uq_action_executions_idempotency_key", ["idempotency_key"])

    with op.batch_alter_table("action_approvals") as batch:
        batch.drop_constraint("fk_action_approvals_actor_user_id", type_="foreignkey")
        batch.drop_column("actor_user_id")
    _drop_scoped_indexes("action_approvals", "idempotency_key")
    with op.batch_alter_table("action_approvals") as batch:
        batch.create_unique_constraint("uq_action_approvals_idempotency_key", ["idempotency_key"])

    _drop_scoped_indexes("reconciliation_exceptions", "fingerprint")
    op.create_index(
        "ix_reconciliation_exceptions_fingerprint",
        "reconciliation_exceptions",
        ["fingerprint"],
        unique=True,
    )
