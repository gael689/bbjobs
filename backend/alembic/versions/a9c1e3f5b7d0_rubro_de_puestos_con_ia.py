"""Marca de los puestos que ya se le preguntaron a la IA (`experiences.industry_ai_title`)

Clasificador de puestos (services/ai/rubros_ia.py): el título con que ya se preguntó el rubro, para
no repetirlo (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §3.2).

Revision ID: a9c1e3f5b7d0
Revises: b8d0f2a4c6e9
Create Date: 2026-12-14
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9c1e3f5b7d0"
down_revision: Union[str, None] = "b8d0f2a4c6e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("experiences", sa.Column("industry_ai_title", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("experiences", "industry_ai_title")
