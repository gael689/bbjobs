"""Votos de Talency («Está bien / No va») sobre lo que ordena la IA.

Revision ID: d3f5a7b9c1e2
Revises: c2e4a6b8d0f1
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d3f5a7b9c1e2"
down_revision = "c2e4a6b8d0f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_ai_votes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("context_key", sa.String(80), nullable=False),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("vote", sa.SmallInteger(), nullable=False),
        sa.Column("reason", sa.String(30), nullable=True),
        sa.Column("position", sa.Integer(), nullable=True),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("evaluated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("context_key", "candidate_id", name="uq_admin_ai_votes_context_candidate"),
    )
    op.create_index("ix_admin_ai_votes_candidate_id", "admin_ai_votes", ["candidate_id"])
    # La app puede conectarse con un rol sin DDL: que alcance la tabla nueva como las demás.
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN "
               "GRANT SELECT, INSERT, UPDATE, DELETE ON admin_ai_votes TO app_user; END IF; END $$")


def downgrade() -> None:
    op.drop_table("admin_ai_votes")
