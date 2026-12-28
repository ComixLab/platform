"""Add started_at and completed_at timestamps to stage_runs.

Revision ID: 0002_stage_run_timestamps
Revises: 0001_initial_schema
Create Date: 2026-12-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0002_stage_run_timestamps"
down_revision: str | None = "0001_initial_schema"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "stage_runs",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "stage_runs",
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("stage_runs", "completed_at")
    op.drop_column("stage_runs", "started_at")
