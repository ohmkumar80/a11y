"""History of AI tool runs (generate text, translate, edit, assessments ...).

Revision ID: 0025
Revises: 0024
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "tool_runs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", pg.UUID(as_uuid=True)),
        sa.Column("tool", sa.String(30), nullable=False),
        sa.Column("status", sa.String(8), server_default="READY", nullable=False),
        sa.Column("inputs", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("output", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("error_code", sa.String(40)),
        sa.Column("provider_id", sa.String(60)),
        sa.Column("model_id", sa.String(60)),
        sa.Column("byok", sa.Boolean, server_default=sa.text("false"), nullable=False),
        sa.Column("tokens_in", sa.Integer, server_default="0", nullable=False),
        sa.Column("tokens_out", sa.Integer, server_default="0", nullable=False),
        sa.Column("latency_ms", sa.Integer, server_default="0", nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.CheckConstraint("status IN ('READY', 'FAILED')", name="ck_tool_run_status"),
    )
    op.create_index("ix_tool_runs_organization_id", "tool_runs", ["organization_id"])
    op.create_index("ix_tool_runs_org_tool", "tool_runs", ["organization_id", "tool", "created_at"])
    op.create_index("ix_tool_runs_expiry", "tool_runs", ["expires_at"])
    op.execute("ALTER TABLE tool_runs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tool_runs FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON tool_runs USING (organization_id = app_org_id()) "
        "WITH CHECK (organization_id = app_org_id())"
    )


def downgrade() -> None:
    op.drop_table("tool_runs")
