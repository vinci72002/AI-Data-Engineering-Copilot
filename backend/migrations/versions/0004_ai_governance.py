"""Execution plans, configuration and append-only usage events."""

import sqlalchemy as sa
from alembic import op

revision = "0004_ai_governance"
down_revision = "0003_requirement_artifacts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_execution_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("run_id", sa.Uuid(), unique=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("result", sa.JSON()),
    )
    op.create_index("ix_ai_execution_plans_project_id", "ai_execution_plans", ["project_id"])
    op.create_table(
        "ai_usage_events",
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("ai_execution_plans.id"), primary_key=True),
        sa.Column("attempt", sa.Integer(), primary_key=True),
        sa.Column("event", sa.String(12), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table("ai_configuration", sa.Column("key", sa.String(180), primary_key=True),
                    sa.Column("payload", sa.JSON(), nullable=False))


def downgrade():
    op.drop_table("ai_usage_events")
    op.drop_table("ai_execution_plans")
    op.drop_table("ai_configuration")
