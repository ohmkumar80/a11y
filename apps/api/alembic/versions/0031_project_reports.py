"""Project reports and the project VPAT (ADR 0033, PROJECT_PLAN 3.25 slice D).

Revision ID: 0031
Revises: 0030

A report or VPAT can now belong to a project instead of one scan: it names the results it was built from (``result_ids``, scan page ids,
frozen when it was requested) and the audits they came from (``scan_ids``). Additive: existing rows are untouched.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

KINDS = "'audit_pdf', 'audit_docx', 'audit_csv', 'vpat_pdf', 'vpat_docx', 'project_pdf', 'project_docx', 'project_csv'"


def _cols(table: str) -> None:
    op.add_column(
        table,
        sa.Column(
            "project_id", pg.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE")
        ),
    )
    op.add_column(
        table,
        sa.Column(
            "scan_ids",
            pg.ARRAY(pg.UUID(as_uuid=True)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column(
        table,
        sa.Column(
            "result_ids",
            pg.ARRAY(pg.UUID(as_uuid=True)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.alter_column(table, "scan_id", existing_type=pg.UUID(as_uuid=True), nullable=True)
    op.create_check_constraint(
        f"ck_{table}_owner", table, "scan_id IS NOT NULL OR project_id IS NOT NULL"
    )


def upgrade() -> None:
    _cols("reports")
    op.add_column(
        "reports",
        sa.Column("scope", pg.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.execute("ALTER TABLE reports DROP CONSTRAINT ck_report_kind")
    op.execute(f"ALTER TABLE reports ADD CONSTRAINT ck_report_kind CHECK (kind IN ({KINDS}))")
    op.create_index("ix_reports_project", "reports", ["project_id", "created_at"])
    _cols("vpat_reports")
    op.execute(
        "CREATE UNIQUE INDEX uq_vpat_project_std_edition ON vpat_reports (project_id, standard, edition) WHERE project_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX uq_vpat_project_std_edition")
    op.drop_index("ix_reports_project", table_name="reports")
    op.execute("DELETE FROM vpat_reports WHERE scan_id IS NULL")
    op.execute("DELETE FROM reports WHERE scan_id IS NULL")
    for table in ("vpat_reports", "reports"):
        op.drop_constraint(f"ck_{table}_owner", table)
        op.alter_column(table, "scan_id", existing_type=pg.UUID(as_uuid=True), nullable=False)
        op.drop_column(table, "result_ids")
        op.drop_column(table, "scan_ids")
        op.drop_column(table, "project_id")
    op.drop_column("reports", "scope")
    op.execute("ALTER TABLE reports DROP CONSTRAINT ck_report_kind")
    op.execute(
        "ALTER TABLE reports ADD CONSTRAINT ck_report_kind CHECK (kind IN ('audit_pdf', 'audit_docx', 'audit_csv', 'vpat_pdf', 'vpat_docx'))"
    )
