"""Baseline schema: 11 domain tables + knowledge_chunk + audit_log.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    from gogo_travel.infrastructure.tables import Base

    Base.metadata.create_all(op.get_bind())


def downgrade() -> None:
    from gogo_travel.infrastructure.tables import Base

    Base.metadata.drop_all(op.get_bind())
