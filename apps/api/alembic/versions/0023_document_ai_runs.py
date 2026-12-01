"""AI-drafted fix suggestions for documents (ADR 0026).

Revision ID: 0023
Revises: 0022
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "document_ai_runs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "audit_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("document_audits.id", ondelete="SET NULL"),
        ),
        sa.Column("status", sa.String(10), server_default="QUEUED", nullable=False),
        sa.Column("result", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("error_code", sa.String(40)),
        sa.Column("error_detail", sa.Text),
        sa.Column("created_by", pg.UUID(as_uuid=True)),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", TS),
        sa.Column("finished_at", TS),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'READY', 'FAILED')", name="ck_document_ai_run_status"
        ),
    )
    op.create_index("ix_document_ai_runs_organization_id", "document_ai_runs", ["organization_id"])
    op.create_index("ix_document_ai_runs_doc", "document_ai_runs", ["document_id", "created_at"])
    op.execute(
        "CREATE UNIQUE INDEX uq_document_ai_run_active ON document_ai_runs (document_id) "
        "WHERE status IN ('QUEUED', 'RUNNING')"
    )
    op.execute("ALTER TABLE document_ai_runs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE document_ai_runs FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON document_ai_runs USING (organization_id = app_org_id()) WITH CHECK (organization_id = app_org_id())"
    )
    op.execute("REVOKE UPDATE ON document_ai_runs FROM a11y_app")
    op.execute(
        "GRANT UPDATE (audit_id, status, result, error_code, error_detail, updated_at, started_at, finished_at) "
        "ON document_ai_runs TO a11y_app"
    )


def downgrade() -> None:
    op.drop_table("document_ai_runs")
