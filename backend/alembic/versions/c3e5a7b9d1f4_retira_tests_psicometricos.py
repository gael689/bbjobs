"""Retira los tests psicométricos (tablas y `plans.includes_psychometric_results`)

Talency no tiene licencia de ningún test ni psicóloga matriculada, y en la Provincia de Buenos Aires
la evaluación de la personalidad es ejercicio de la psicología (Ley 10.306). Los reemplazan los
formularios por búsqueda (docs/referencia/FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §2.6).

Nunca hubo pantalla para tomarlos, así que no debería haber respuestas. Por las dudas, si hay
alguna fila en `test_submissions` la migración se frena en vez de borrar datos de personas.

Revision ID: c3e5a7b9d1f4
Revises: b2d4f6a8c0e3
Create Date: 2026-12-10
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3e5a7b9d1f4"
down_revision: Union[str, None] = "b2d4f6a8c0e3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    hay = op.get_bind().execute(sa.text("SELECT count(*) FROM test_submissions")).scalar()
    if hay:
        raise RuntimeError(
            f"test_submissions tiene {hay} filas: revisarlas a mano antes de retirar los tests psicométricos.")
    op.drop_table("test_answers")
    op.drop_table("test_submissions")
    op.drop_table("test_question_options")
    op.drop_table("test_questions")
    op.drop_index("ix_psychometric_tests_slug", table_name="psychometric_tests")
    op.drop_table("psychometric_tests")
    op.drop_column("plans", "includes_psychometric_results")


def downgrade() -> None:
    op.add_column("plans", sa.Column("includes_psychometric_results", sa.Boolean(), nullable=False,
                                     server_default=sa.false()))
    op.create_table(
        "psychometric_tests",
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("slug", sa.String(length=255), nullable=False),
        sa.Column("scoring_method", sa.String(length=50), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_psychometric_tests_slug", "psychometric_tests", ["slug"], unique=True)
    op.create_table(
        "test_questions",
        sa.Column("test_id", sa.UUID(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("order", sa.Integer(), nullable=False),
        sa.Column("question_type", sa.String(length=50), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["test_id"], ["psychometric_tests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "test_question_options",
        sa.Column("question_id", sa.UUID(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("order", sa.Integer(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["question_id"], ["test_questions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "test_submissions",
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("test_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidate_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["test_id"], ["psychometric_tests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "test_answers",
        sa.Column("submission_id", sa.UUID(), nullable=False),
        sa.Column("question_id", sa.UUID(), nullable=False),
        sa.Column("selected_option_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["question_id"], ["test_questions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["selected_option_id"], ["test_question_options.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submission_id"], ["test_submissions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
