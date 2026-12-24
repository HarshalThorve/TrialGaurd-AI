"""Add eligibility_metadata JSON column on clinical_trials.

Revision ID: 0003_trial_eligibility_metadata
Revises: 0002_pg_audit_rls
Create Date: 2026-12-23
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_trial_eligibility_metadata"
down_revision = "0002_pg_audit_rls"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return any(col["name"] == column for col in inspector.get_columns(table))


def upgrade() -> None:
    if not _has_column("clinical_trials", "eligibility_metadata"):
        op.add_column(
            "clinical_trials",
            sa.Column(
                "eligibility_metadata",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            ),
        )


def downgrade() -> None:
    if _has_column("clinical_trials", "eligibility_metadata"):
        op.drop_column("clinical_trials", "eligibility_metadata")
