"""Versioned requirements, workflow events, questions and baselines."""
import sqlalchemy as sa
from alembic import op

revision = "0003_requirement_artifacts"
down_revision = "0002_sources"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "requirement_artifacts",
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id"), primary_key=True),
        sa.Column("kind", sa.String(20), primary_key=True),
        sa.Column("artifact_id", sa.Uuid(), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("requirement_artifacts")
