"""Screen reader audit: one reading per scanned page and its anomalies (ADR 0037, US-384 to US-387, US-391).

Revision ID: 0037
Revises: 0036

Additive: two new tables and the ``screen_reader_audit`` entitlement (every plan: the free phase).

``page_readings`` is what a virtual screen reader said on a page, the browser's accessibility tree, and counts. It is written once and never edited (evidence).
``reading_anomalies`` are the suspects the checks by code found, one row each. The AI verdict (US-387) and a person's review (US-391) are added to the same row, so
they can be updated; the finding itself (type, element, message) never changes.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def _org():
    return sa.Column(
        "organization_id",
        pg.UUID(as_uuid=True),
        sa.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )


def _fk(name, table):
    return sa.Column(
        name,
        pg.UUID(as_uuid=True),
        sa.ForeignKey(f"{table}.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "page_readings",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _org(),
        _fk("scan_id", "scan_jobs"),
        _fk("page_id", "scan_pages"),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("error_code", sa.String(40)),
        sa.Column("tier", sa.SmallInteger, server_default="1", nullable=False),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("reader_name", sa.String(60)),
        sa.Column("reader_version", sa.String(20)),
        sa.Column("steps", pg.JSONB, server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("step_count", sa.Integer, server_default="0", nullable=False),
        sa.Column("tree", sa.Text),
        sa.Column("truncated", sa.Boolean, server_default=sa.false(), nullable=False),
        sa.Column("reason", sa.String(20)),
        sa.Column("duration_ms", sa.Integer, server_default="0", nullable=False),
        sa.Column("counts", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("capped", sa.Boolean, server_default=sa.false(), nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("page_id", name="uq_reading_page"),
        sa.CheckConstraint("status IN ('OK', 'FAILED')", name="ck_reading_status"),
    )
    op.create_index("ix_page_readings_organization_id", "page_readings", ["organization_id"])
    op.create_index("ix_page_readings_scan", "page_readings", ["scan_id"])

    op.create_table(
        "reading_anomalies",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _org(),
        _fk("scan_id", "scan_jobs"),
        _fk("page_id", "scan_pages"),
        _fk("reading_id", "page_readings"),
        sa.Column("key", sa.String(16), nullable=False),
        sa.Column("type", sa.String(24), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("sc", pg.ARRAY(sa.String), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("xpath", sa.Text, nullable=False),
        sa.Column("tag", sa.String(40)),
        sa.Column("rect", pg.JSONB),
        sa.Column("step_index", sa.Integer),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("spoken", pg.JSONB, server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("shown", sa.Text),
        sa.Column("detail", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("aria", sa.Text),
        sa.Column(
            "crop", sa.LargeBinary
        ),  # a small JPEG of the element, for the AI check and the report; absent when no pictures are allowed
        # The AI check (US-387)
        sa.Column("ai_status", sa.String(12), server_default="pending", nullable=False),
        sa.Column("ai_verdict", sa.String(14)),
        sa.Column("ai_confidence", sa.Numeric(3, 2)),
        sa.Column("ai_reason", sa.Text),
        sa.Column("ai_suggestion", sa.Text),
        sa.Column("ai_model", sa.String(80)),
        sa.Column("ai_unavailable_reason", sa.String(40)),
        sa.Column("ai_checked_at", TS),
        # A person's review (US-391)
        sa.Column("review_status", sa.String(12), server_default="none", nullable=False),
        sa.Column(
            "reviewed_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("reviewed_at", TS),
        sa.Column("review_note", sa.Text),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("reading_id", "key", name="uq_anomaly_reading_key"),
        sa.CheckConstraint(
            "type IN ('unnamed_control', 'generic_name', 'file_name_as_name', 'name_mismatch', 'visible_not_spoken', 'order_mismatch')",
            name="ck_anomaly_type",
        ),
        sa.CheckConstraint(
            "severity IN ('critical', 'serious', 'moderate', 'minor')", name="ck_anomaly_severity"
        ),
        sa.CheckConstraint(
            "ai_status IN ('pending', 'checked', 'unavailable', 'skipped')",
            name="ck_anomaly_ai_status",
        ),
        sa.CheckConstraint(
            "ai_verdict IS NULL OR ai_verdict IN ('confirmed', 'not_a_problem', 'unsure')",
            name="ck_anomaly_ai_verdict",
        ),
        sa.CheckConstraint(
            "review_status IN ('none', 'needed', 'confirmed', 'dismissed')",
            name="ck_anomaly_review",
        ),
    )
    op.create_index(
        "ix_reading_anomalies_organization_id", "reading_anomalies", ["organization_id"]
    )
    op.create_index("ix_reading_anomalies_scan", "reading_anomalies", ["scan_id", "type"])
    op.create_index(
        "ix_reading_anomalies_review", "reading_anomalies", ["organization_id", "review_status"]
    )

    for table in ("page_readings", "reading_anomalies"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} USING (organization_id = app_org_id()) WITH CHECK (organization_id = app_org_id())"
        )
    # A reading is evidence of what the page said when it was scanned: written once, never edited.
    op.execute("REVOKE UPDATE ON page_readings FROM a11y_app")

    op.execute(
        "INSERT INTO plan_entitlements (plan_id, feature_key, enabled, limit_value) VALUES "
        "('TRIAL', 'screen_reader_audit', true, NULL), ('STARTER', 'screen_reader_audit', true, NULL), "
        "('GROWTH', 'screen_reader_audit', true, NULL), ('ENTERPRISE', 'screen_reader_audit', true, NULL) "
        "ON CONFLICT DO NOTHING"
    )


def downgrade() -> None:
    op.execute("DELETE FROM plan_entitlements WHERE feature_key = 'screen_reader_audit'")
    op.drop_table("reading_anomalies")
    op.drop_table("page_readings")
