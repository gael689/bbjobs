"""Desbloqueo gratis por mes de un perfil recomendado por la IA, según el plan

plans.free_recommendation_unlocks_per_month (plan gratis: 1) y talent_unlocks sin pack
(free_month + job_id). Todos los planes que ya existen arrancan en 1. FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §4.

Revision ID: a7c9e1f3b5d8
Revises: f6b8d0e2a4c7
Create Date: 2026-12-10
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a7c9e1f3b5d8'
down_revision: Union[str, None] = 'f6b8d0e2a4c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('plans', sa.Column('free_recommendation_unlocks_per_month', sa.Integer(),
                                     server_default='0', nullable=False))
    op.execute("UPDATE plans SET free_recommendation_unlocks_per_month = 1")
    op.add_column('talent_unlocks', sa.Column('free_month', sa.Date(), nullable=True))
    op.add_column('talent_unlocks', sa.Column('job_id', sa.UUID(), nullable=True))
    op.create_foreign_key('fk_talent_unlocks_job_id', 'talent_unlocks', 'job_postings', ['job_id'], ['id'],
                          ondelete='SET NULL')
    op.alter_column('talent_unlocks', 'pack_id', existing_type=sa.UUID(), nullable=True)
    op.create_check_constraint('ck_talent_unlocks_pack_or_free', 'talent_unlocks',
                               'pack_id IS NOT NULL OR free_month IS NOT NULL')
    op.create_index('ix_talent_unlocks_company_free_month', 'talent_unlocks', ['company_id', 'free_month'],
                    postgresql_where=sa.text('free_month IS NOT NULL'))


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT count(*) FROM talent_unlocks WHERE pack_id IS NULL")).scalar():
        raise RuntimeError("Hay desbloqueos gratis del mes: no se puede volver atrás sin perderlos.")
    op.drop_index('ix_talent_unlocks_company_free_month', table_name='talent_unlocks')
    op.drop_constraint('ck_talent_unlocks_pack_or_free', 'talent_unlocks', type_='check')
    op.alter_column('talent_unlocks', 'pack_id', existing_type=sa.UUID(), nullable=False)
    op.drop_constraint('fk_talent_unlocks_job_id', 'talent_unlocks', type_='foreignkey')
    op.drop_column('talent_unlocks', 'job_id')
    op.drop_column('talent_unlocks', 'free_month')
    op.drop_column('plans', 'free_recommendation_unlocks_per_month')
