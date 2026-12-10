"""Buscador con IA de Talency: frases (talent_searches) y evaluaciones (talent_search_evals)

FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §3. Retención de 30 días.

Revision ID: b8d0f2a4c6e9
Revises: a7c9e1f3b5d8
Create Date: 2026-12-10 11:15:13.801927

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b8d0f2a4c6e9'
down_revision: Union[str, None] = 'a7c9e1f3b5d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('talent_searches',
    sa.Column('query_hash', sa.String(length=64), nullable=False),
    sa.Column('phrase', sa.Text(), nullable=False),
    sa.Column('requirements', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('discarded', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('vectors', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('extracted_with_ai', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('query_hash')
    )
    op.create_table('talent_search_evals',
    sa.Column('query_hash', sa.String(length=64), nullable=False),
    sa.Column('candidate_id', sa.UUID(), nullable=False),
    sa.Column('ficha_hash', sa.String(length=64), nullable=True),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('req_evals', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('evidence', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('reasons', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('score', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.ForeignKeyConstraint(['candidate_id'], ['candidate_profiles.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['query_hash'], ['talent_searches.query_hash'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('query_hash', 'candidate_id', name='uq_talent_search_evals_query_candidate')
    )
    op.create_index(op.f('ix_talent_search_evals_candidate_id'), 'talent_search_evals', ['candidate_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_talent_search_evals_candidate_id'), table_name='talent_search_evals')
    op.drop_table('talent_search_evals')
    op.drop_table('talent_searches')
