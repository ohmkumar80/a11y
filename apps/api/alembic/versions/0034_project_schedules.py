"""Scheduled re-audits of chosen pages (ADR 0034, US-380).

Revision ID: 0034
Revises: 0033
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "project_schedules",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("frequency", sa.String(8), nullable=False),
        sa.Column("page_ids", pg.ARRAY(pg.UUID(as_uuid=True)), nullable=False),
        sa.Column("standards", pg.ARRAY(sa.String), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("enabled", sa.Boolean, server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("next_run_at", TS, nullable=False),
        sa.Column("last_run_at", TS),
        sa.Column(
            "last_scan_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("scan_jobs.id", ondelete="SET NULL"),
        ),
        sa.Column("last_error", sa.Text),
        sa.Column("runs", sa.Integer, server_default="0", nullable=False),
        sa.CheckConstraint(
            "frequency IN ('daily', 'weekly', 'monthly')", name="ck_schedule_frequency"
        ),
        sa.CheckConstraint("cardinality(page_ids) BETWEEN 1 AND 1000", name="ck_schedule_pages"),
    )
    op.create_index(
        "ix_project_schedules_organization_id", "project_schedules", ["organization_id"]
    )
    op.create_index("ix_project_schedules_project", "project_schedules", ["project_id"])
    op.create_index(
        "ix_project_schedules_due",
        "project_schedules",
        ["next_run_at"],
        postgresql_where=sa.text("enabled"),
    )
    on_project = "organization_id = app_org_id() AND EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id)"
    op.execute("ALTER TABLE project_schedules ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE project_schedules FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY project_rows ON project_schedules USING ({on_project}) WITH CHECK ({on_project})"
    )
    # The scheduler (the admin role) claims due schedules and records what each run did.
    op.execute("GRANT UPDATE ON project_schedules TO a11y_admin")
    op.add_column(
        "scan_jobs",
        sa.Column(
            "schedule_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("project_schedules.id", ondelete="SET NULL"),
        ),
    )
    op.create_index("ix_scan_jobs_schedule", "scan_jobs", ["schedule_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_scan_jobs_schedule", table_name="scan_jobs")
    op.drop_column("scan_jobs", "schedule_id")
    op.drop_table("project_schedules")
