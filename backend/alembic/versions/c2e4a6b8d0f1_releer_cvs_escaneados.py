"""Volver a leer los CVs escaneados, ahora con OCR.

Se borra la marca "scanned" para que las tareas de lectura y de índice los tomen de nuevo.

Revision ID: c2e4a6b8d0f1
Revises: a9c1e3f5b7d0
"""
from alembic import op

revision = "c2e4a6b8d0f1"
down_revision = "a9c1e3f5b7d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM candidate_ai_index WHERE candidate_id IN "
               "(SELECT candidate_id FROM candidate_cv_texts WHERE status = 'scanned')")
    op.execute("DELETE FROM candidate_cv_texts WHERE status = 'scanned'")
    op.execute("DELETE FROM candidate_cv_search WHERE status = 'scanned'")


def downgrade() -> None:
    pass   # son datos derivados del CV: se vuelven a generar solos
