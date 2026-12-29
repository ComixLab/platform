"""Record which exporter backend an export was requested from (ADR-0020).

Revision ID: 0004_export_backend
Revises: 0003_exports
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0004_export_backend"
down_revision: str | None = "0003_exports"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "exports",
        sa.Column("backend", sa.String(32), nullable=False, server_default="stub"),
    )


def downgrade() -> None:
    op.drop_column("exports", "backend")
