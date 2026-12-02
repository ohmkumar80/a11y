"""Project pages and discovery runs (ADR 0031, PROJECT_PLAN 3.25 slice B), and the plan limits that cap them.

Revision ID: 0029
Revises: 0028

Both tables follow their project: a row is visible when the organisation rule holds and its project is visible to the person
(the subquery is filtered by the projects policy, ADR 0030). Plan limits are launch placeholders like the others: change them in /admin.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
RUN_STATUS = "'QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED'"
# plan -> (pages_per_project, projects_max); None = unlimited
LIMITS = {
    "TRIAL": (200, 3),
    "STARTER": (500, 5),
    "GROWTH": (2000, 25),
    "ENTERPRISE": (10000, None),
}


def _org():
    return sa.Column(
        "organization_id",
        pg.UUID(as_uuid=True),
        sa.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )


def _project():
    return sa.Column(
        "project_id",
        pg.UUID(as_uuid=True),
        sa.ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "discovery_runs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _org(),
        _project(),
        sa.Column("status", sa.String(10), server_default="QUEUED", nullable=False),
        sa.Column("requested_by", pg.UUID(as_uuid=True)),
        sa.Column("max_pages", sa.Integer, nullable=False),
        sa.Column("max_depth", sa.Integer, nullable=False),
        sa.Column("verified", sa.Boolean, server_default=sa.text("false"), nullable=False),
        sa.Column("pages_found", sa.Integer, server_default="0", nullable=False),
        sa.Column("pages_new", sa.Integer, server_default="0", nullable=False),
        sa.Column("pages_removed", sa.Integer, server_default="0", nullable=False),
        sa.Column("pages_changed", sa.Integer, server_default="0", nullable=False),
        sa.Column("capped", sa.Boolean, server_default=sa.text("false"), nullable=False),
        sa.Column("sources", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("diff", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("error_code", sa.String(40)),
        sa.Column("error_detail", sa.Text),
        sa.Column("attempts", sa.Integer, server_default="0", nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", TS),
        sa.Column("heartbeat_at", TS),
        sa.Column("finished_at", TS),
        sa.CheckConstraint(f"status IN ({RUN_STATUS})", name="ck_discovery_status"),
    )
    op.create_index("ix_discovery_runs_organization_id", "discovery_runs", ["organization_id"])
    op.create_index("ix_discovery_runs_project", "discovery_runs", ["project_id", "created_at"])
    op.create_table(
        "project_pages",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _org(),
        _project(),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("canonical_url", sa.Text),
        sa.Column("title", sa.Text),
        sa.Column("section", sa.String(120), server_default="", nullable=False),
        sa.Column("template_key", sa.String(16)),
        sa.Column("http_status", sa.Integer),
        sa.Column("error_code", sa.String(40)),
        sa.Column("error_detail", sa.Text),
        sa.Column("redirect_to", sa.Text),
        sa.Column("depth", sa.Integer),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("excluded", sa.Boolean, server_default=sa.text("false"), nullable=False),
        sa.Column("excluded_by", sa.String(8)),
        sa.Column("first_seen", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen", TS),
        sa.Column("removed_at", TS),
        sa.Column("run_id", pg.UUID(as_uuid=True)),
        sa.CheckConstraint("source IN ('sitemap', 'link', 'manual', 'csv')", name="ck_page_source"),
        sa.CheckConstraint("excluded_by IN ('manual', 'pattern')", name="ck_page_excluded_by"),
        sa.UniqueConstraint("project_id", "url", name="uq_project_page"),
    )
    op.create_index("ix_project_pages_organization_id", "project_pages", ["organization_id"])
    op.create_index("ix_project_pages_section", "project_pages", ["project_id", "section"])
    op.create_index("ix_project_pages_template", "project_pages", ["project_id", "template_key"])

    on_project = "organization_id = app_org_id() AND EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id)"
    for t in ("discovery_runs", "project_pages"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY project_rows ON {t} USING ({on_project}) WITH CHECK ({on_project})"
        )
    op.execute("GRANT UPDATE, INSERT ON discovery_runs TO a11y_admin")

    for plan, (pages, projects) in LIMITS.items():
        for key, value in (("pages_per_project", pages), ("projects_max", projects)):
            v = "NULL" if value is None else str(value)
            op.execute(
                f"INSERT INTO plan_entitlements (plan_id, feature_key, enabled, limit_value) "
                f"SELECT '{plan}', '{key}', true, {v} WHERE EXISTS (SELECT 1 FROM plans WHERE id = '{plan}') "
                f"ON CONFLICT DO NOTHING"
            )


def downgrade() -> None:
    op.execute(
        "DELETE FROM plan_entitlements WHERE feature_key IN ('pages_per_project', 'projects_max')"
    )
    op.drop_table("project_pages")
    op.drop_table("discovery_runs")
