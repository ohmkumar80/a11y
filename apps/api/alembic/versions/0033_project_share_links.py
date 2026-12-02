"""Read-only share links for a project (ADR 0034, US-379).

Revision ID: 0033
Revises: 0032

Only a hash of the token is stored. The management rows follow their project (a person sees a project's links when they can see the project);
the public endpoints look a token up as the organisation, after reading the organisation from the token's own prefix.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "project_share_links",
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
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("revoked_at", TS),
        sa.Column("last_used_at", TS),
        sa.Column("use_count", sa.Integer, server_default="0", nullable=False),
        sa.UniqueConstraint("token_hash", name="uq_share_token"),
    )
    op.create_index(
        "ix_project_share_links_organization_id", "project_share_links", ["organization_id"]
    )
    op.create_index(
        "ix_project_share_links_project", "project_share_links", ["project_id", "created_at"]
    )
    on_project = "organization_id = app_org_id() AND EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id)"
    op.execute("ALTER TABLE project_share_links ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE project_share_links FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY project_rows ON project_share_links USING ({on_project}) WITH CHECK ({on_project})"
    )
    # A link's identity never changes (create another instead); only its use and its withdrawal are recorded.
    op.execute("REVOKE UPDATE, DELETE ON project_share_links FROM a11y_app")
    op.execute(
        "GRANT UPDATE (revoked_at, last_used_at, use_count) ON project_share_links TO a11y_app"
    )


def downgrade() -> None:
    op.drop_table("project_share_links")
