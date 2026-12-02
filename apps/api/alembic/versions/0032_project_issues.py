"""Issues that last across audits, with assignees and comments (ADR 0034, PROJECT_PLAN 3.25 slice E).

Revision ID: 0032
Revises: 0031

Three tables that follow their project (a row is visible when its project is, like project pages), and a marker on audits for the ones that have been
counted into the project's issues.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
STATUSES = "'open', 'fixed', 'ignored', 'accepted_risk'"
EVENTS = "'detected', 'resolved', 'reopened', 'status', 'assigned', 'comment'"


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
    op.add_column("scan_jobs", sa.Column("issues_synced_at", TS))
    op.create_table(
        "project_issues",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _org(),
        _project(),
        sa.Column("fingerprint", sa.String(32), nullable=False),
        sa.Column("rule", sa.String(120), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("sc", pg.ARRAY(sa.String), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("status", sa.String(14), server_default="open", nullable=False),
        sa.Column("status_note", sa.Text),
        sa.Column(
            "assignee_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column(
            "first_audit_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("scan_jobs.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "last_audit_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("scan_jobs.id", ondelete="SET NULL"),
        ),
        sa.Column("first_seen_at", TS, nullable=False),
        sa.Column("last_seen_at", TS, nullable=False),
        sa.Column("fixed_at", TS),
        sa.Column("pages_now", sa.Integer, server_default="0", nullable=False),
        sa.Column("pages_ever", sa.Integer, server_default="0", nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(f"status IN ({STATUSES})", name="ck_issue_status"),
        sa.CheckConstraint(
            "severity IN ('critical', 'serious', 'moderate', 'minor')", name="ck_issue_severity"
        ),
        sa.UniqueConstraint("project_id", "fingerprint", name="uq_project_issue"),
    )
    op.create_index("ix_project_issues_organization_id", "project_issues", ["organization_id"])
    op.create_index(
        "ix_project_issues_list", "project_issues", ["project_id", "status", "severity"]
    )
    op.create_index("ix_project_issues_assignee", "project_issues", ["assignee_id"])
    op.create_table(
        "project_issue_pages",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _org(),
        _project(),
        sa.Column(
            "issue_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("project_issues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("found", sa.Boolean, nullable=False),
        sa.Column("first_seen_at", TS, nullable=False),
        sa.Column("last_seen_at", TS, nullable=False),
        sa.Column(
            "last_audit_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("scan_jobs.id", ondelete="SET NULL"),
        ),
        sa.UniqueConstraint("issue_id", "url", name="uq_issue_page"),
    )
    op.create_index(
        "ix_project_issue_pages_organization_id", "project_issue_pages", ["organization_id"]
    )
    op.create_index(
        "ix_project_issue_pages_project_url", "project_issue_pages", ["project_id", "url"]
    )
    op.create_table(
        "project_issue_events",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _org(),
        _project(),
        sa.Column(
            "issue_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("project_issues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column(
            "actor_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column(
            "audit_id", pg.UUID(as_uuid=True), sa.ForeignKey("scan_jobs.id", ondelete="SET NULL")
        ),
        sa.Column("detail", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(f"kind IN ({EVENTS})", name="ck_issue_event_kind"),
    )
    op.create_index(
        "ix_project_issue_events_organization_id", "project_issue_events", ["organization_id"]
    )
    op.create_index(
        "ix_project_issue_events_issue", "project_issue_events", ["issue_id", "created_at"]
    )
    op.create_index("ix_project_issue_events_audit", "project_issue_events", ["audit_id"])
    on_project = "organization_id = app_org_id() AND EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id)"
    for t in ("project_issues", "project_issue_pages", "project_issue_events"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY project_rows ON {t} USING ({on_project}) WITH CHECK ({on_project})"
        )
    # History is not rewritten: events can be added, never changed or removed by the app role.
    op.execute("REVOKE UPDATE, DELETE ON project_issue_events FROM a11y_app")


def downgrade() -> None:
    op.drop_table("project_issue_events")
    op.drop_table("project_issue_pages")
    op.drop_table("project_issues")
    op.drop_column("scan_jobs", "issues_synced_at")
