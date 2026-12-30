"""Add user_memory table for long-term user memory.

Revision ID: 0002_user_memory
Revises: 0001_baseline
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_user_memory"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    from gogo_travel.infrastructure.tables import UserMemoryTable

    UserMemoryTable.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    from gogo_travel.infrastructure.tables import UserMemoryTable

    UserMemoryTable.__table__.drop(op.get_bind(), checkfirst=True)
