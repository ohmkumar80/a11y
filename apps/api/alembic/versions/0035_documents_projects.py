"""Projects that hold documents (ADR 0034, US-382).

Revision ID: 0035
Revises: 0034
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE projects DROP CONSTRAINT ck_project_type")
    op.execute(
        "ALTER TABLE projects ADD CONSTRAINT ck_project_type CHECK (type IN ('website', 'documents'))"
    )
    op.add_column(
        "documents",
        sa.Column(
            "project_id", pg.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="SET NULL")
        ),
    )
    op.create_index("ix_documents_project", "documents", ["project_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_documents_project", table_name="documents")
    op.drop_column("documents", "project_id")
    op.execute("DELETE FROM projects WHERE type = 'documents'")
    op.execute("ALTER TABLE projects DROP CONSTRAINT ck_project_type")
    op.execute("ALTER TABLE projects ADD CONSTRAINT ck_project_type CHECK (type IN ('website'))")
