"""Signed-in audits: one test-account login per project (ADR 0036, US-230).

Revision ID: 0036
Revises: 0035

Additive: one new table, one column on scan_jobs, and the ``authenticated_scans`` entitlement for Growth and Enterprise.

The username and password are encrypted with the platform master key (``*_ct``) and are read only by the web worker when an audit signs in. The table has the
same row-level rule as the other project tables: the organisation, and a project the person may see. Who may change the login is decided in the API (managers
and organisation administrators, with their password again); the credentials never leave the server.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "project_logins",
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
            unique=True,
        ),
        sa.Column("login_url", sa.Text, nullable=False),
        sa.Column("username_ct", sa.Text, nullable=False),
        sa.Column("password_ct", sa.Text, nullable=False),
        sa.Column("username_hint", sa.String(80), nullable=False),
        sa.Column("username_selector", sa.String(200)),
        sa.Column("password_selector", sa.String(200)),
        sa.Column("submit_selector", sa.String(200)),
        sa.Column("success_selector", sa.String(200)),
        sa.Column("screenshots", sa.Boolean, server_default=sa.text("false"), nullable=False),
        sa.Column("enabled", sa.Boolean, server_default=sa.text("true"), nullable=False),
        sa.Column("status", sa.String(10), server_default="UNTESTED", nullable=False),
        sa.Column("consecutive_failures", sa.Integer, server_default="0", nullable=False),
        sa.Column("testing_since", TS),
        sa.Column("last_test_at", TS),
        sa.Column("last_test_ok", sa.Boolean),
        sa.Column("last_test_code", sa.String(40)),
        sa.Column("last_test_detail", sa.Text),
        sa.Column("last_landed_path", sa.String(300)),
        sa.Column("last_used_at", TS),
        sa.Column(
            "created_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column(
            "updated_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('UNTESTED', 'WORKING', 'FAILING')", name="ck_project_login_status"
        ),
    )
    op.create_index("ix_project_logins_organization_id", "project_logins", ["organization_id"])
    on_project = "organization_id = app_org_id() AND EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id)"
    op.execute("ALTER TABLE project_logins ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE project_logins FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY project_rows ON project_logins USING ({on_project}) WITH CHECK ({on_project})"
    )
    op.add_column(
        "scan_jobs",
        sa.Column("authenticated", sa.Boolean, server_default=sa.text("false"), nullable=False),
    )
    op.execute(
        "INSERT INTO plan_entitlements (plan_id, feature_key, enabled, limit_value) VALUES "
        "('GROWTH', 'authenticated_scans', true, NULL), ('ENTERPRISE', 'authenticated_scans', true, NULL) "
        "ON CONFLICT DO NOTHING"
    )


def downgrade() -> None:
    op.execute("DELETE FROM plan_entitlements WHERE feature_key = 'authenticated_scans'")
    op.drop_column("scan_jobs", "authenticated")
    op.drop_table("project_logins")
