"""Rubro de cada puesto (`experiences.industry_id`, `experiences.industry_from_title`)

Lo calcula `services/rubros.py` (reglas, sin IA) desde la tarea del buscador. Para el filtro "Rubro"
del buscador del admin (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §3.2).

Revision ID: e5a7c9d1f3b6
Revises: d4f6b8c0e2a5
Create Date: 2026-12-10
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5a7c9d1f3b6"
down_revision: Union[str, None] = "d4f6b8c0e2a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("experiences", sa.Column(
        "industry_id", sa.UUID(), sa.ForeignKey("industries.id", ondelete="SET NULL"), nullable=True))
    op.add_column("experiences", sa.Column("industry_from_title", sa.String(255), nullable=True))
    op.create_index("ix_experiences_industry", "experiences", ["industry_id", "candidate_id"])


def downgrade() -> None:
    op.drop_index("ix_experiences_industry", table_name="experiences")
    op.drop_column("experiences", "industry_from_title")
    op.drop_column("experiences", "industry_id")
