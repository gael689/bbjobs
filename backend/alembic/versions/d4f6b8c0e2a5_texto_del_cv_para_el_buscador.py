"""Texto del CV para el buscador del admin (`candidate_cv_search`)

Se llena de a poco con la tarea `cv_search_tick` (scheduler). Índice de trigramas sobre la misma
expresión que usa el buscador (`f_unaccent(lower(text))`), como los demás campos de texto.

Revision ID: d4f6b8c0e2a5
Revises: c3e5a7b9d1f4
Create Date: 2026-12-10
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4f6b8c0e2a5"
down_revision: Union[str, None] = "c3e5a7b9d1f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "candidate_cv_search",
        sa.Column("candidate_id", sa.UUID(), sa.ForeignKey("candidate_profiles.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("extracted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_candidate_cv_search_text_trgm ON candidate_cv_search "
        "USING gin (public.f_unaccent(lower(text)) public.gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_candidate_cv_search_text_trgm")
    op.drop_table("candidate_cv_search")
