"""Audits of chosen pages (ADR 0032, PROJECT_PLAN 3.25 slice C).

Revision ID: 0030
Revises: 0029

Additive: a third scan mode ``pages``, the list of pages an audit covers, a link from a re-run to the audit it repeats, and the number of
credits an audit kept when it ended.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE scan_jobs DROP CONSTRAINT ck_scan_mode")
    op.execute(
        "ALTER TABLE scan_jobs ADD CONSTRAINT ck_scan_mode CHECK (mode IN ('single', 'crawl', 'pages'))"
    )
    op.add_column(
        "scan_jobs",
        sa.Column(
            "parent_scan_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("scan_jobs.id", ondelete="SET NULL"),
        ),
    )
    op.add_column("scan_jobs", sa.Column("credits_charged", sa.Integer))
    # A reservation's amount never changes (the app role may not change it, migration 0004); what an audit earned is recorded beside it.
    op.add_column("usage_reservations", sa.Column("charged", sa.Integer))
    op.execute("GRANT UPDATE (charged) ON usage_reservations TO a11y_app")
    op.create_table(
        "scan_job_pages",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "scan_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("scan_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_page_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("project_pages.id", ondelete="SET NULL"),
        ),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.UniqueConstraint("scan_id", "url", name="uq_scan_job_page"),
    )
    op.create_index("ix_scan_job_pages_organization_id", "scan_job_pages", ["organization_id"])
    op.create_index("ix_scan_job_pages_scan", "scan_job_pages", ["scan_id", "position"])
    op.execute("ALTER TABLE scan_job_pages ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE scan_job_pages FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON scan_job_pages USING (organization_id = app_org_id()) "
        "WITH CHECK (organization_id = app_org_id())"
    )


def downgrade() -> None:
    op.drop_table("scan_job_pages")
    op.drop_column("usage_reservations", "charged")
    op.drop_column("scan_jobs", "credits_charged")
    op.drop_column("scan_jobs", "parent_scan_id")
    op.execute("DELETE FROM scan_jobs WHERE mode = 'pages'")
    op.execute("ALTER TABLE scan_jobs DROP CONSTRAINT ck_scan_mode")
    op.execute(
        "ALTER TABLE scan_jobs ADD CONSTRAINT ck_scan_mode CHECK (mode IN ('single', 'crawl'))"
    )
