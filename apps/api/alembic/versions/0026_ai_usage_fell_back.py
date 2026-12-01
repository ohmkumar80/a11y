"""Record whether an AI call was served by a fallback, so the cost view can show the fallback rate.

Revision ID: 0026
Revises: 0025
"""

import sqlalchemy as sa

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_usage",
        sa.Column("fell_back", sa.Boolean, server_default=sa.text("false"), nullable=False),
    )
    op.create_index("ix_ai_usage_task_created", "ai_usage", ["task_key", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_ai_usage_task_created", table_name="ai_usage")
    op.drop_column("ai_usage", "fell_back")
