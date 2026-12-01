"""An organisation's own storage connection, and which target holds each document (ADR 0027).

Revision ID: 0024
Revises: 0023
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "org_storage_connections",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("kind", sa.String(10), server_default="s3", nullable=False),
        sa.Column("bucket", sa.String(80), nullable=False),
        sa.Column("aws_region", sa.String(40), nullable=False),
        sa.Column("endpoint_url", sa.String(300)),
        # Both halves of the key pair are encrypted with the platform master key and never returned (ADR 0027).
        sa.Column("access_key_ct", sa.Text),
        sa.Column("secret_key_ct", sa.Text),
        sa.Column("key_hint", sa.String(8)),
        # `fingerprint` ties a passed test to exactly what was tested, so a saved connection is always one that passed.
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("write_enabled", sa.Boolean, server_default=sa.text("true"), nullable=False),
        sa.Column("status", sa.String(12), server_default="HEALTHY", nullable=False),
        sa.Column("status_since", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("last_test_at", TS),
        sa.Column("last_test_ok", sa.Boolean),
        sa.Column("last_test_code", sa.String(40)),
        sa.Column("last_test_detail", sa.Text),
        sa.Column("last_failure_at", TS),
        sa.Column("last_failure_code", sa.String(40)),
        sa.Column("created_by", pg.UUID(as_uuid=True)),
        sa.Column("updated_by", pg.UUID(as_uuid=True)),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('s3')", name="ck_org_storage_kind"),
        sa.CheckConstraint("status IN ('HEALTHY', 'FAILING')", name="ck_org_storage_status"),
    )
    op.execute("ALTER TABLE org_storage_connections ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE org_storage_connections FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON org_storage_connections USING (organization_id = app_org_id()) "
        "WITH CHECK (organization_id = app_org_id())"
    )

    op.add_column(
        "documents",
        sa.Column("storage_target", sa.String(10), server_default="platform", nullable=False),
    )
    op.create_check_constraint(
        "ck_document_storage_target", "documents", "storage_target IN ('platform', 'org')"
    )
    op.create_index("ix_documents_storage_target", "documents", ["storage_target"])

    # Enterprise may use its own bucket. A platform administrator can grant it to any plan, or to one organisation.
    op.execute(
        "INSERT INTO plan_entitlements (plan_id, feature_key, enabled, limit_value) "
        "VALUES ('ENTERPRISE', 'byo_storage', true, NULL) ON CONFLICT DO NOTHING"
    )


def downgrade() -> None:
    op.execute("DELETE FROM plan_entitlements WHERE feature_key = 'byo_storage'")
    op.drop_index("ix_documents_storage_target", table_name="documents")
    op.drop_constraint("ck_document_storage_target", "documents", type_="check")
    op.drop_column("documents", "storage_target")
    op.drop_table("org_storage_connections")
