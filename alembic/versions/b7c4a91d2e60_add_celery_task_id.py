"""Add Celery task identifier to workflow runs."""

from alembic import op
import sqlalchemy as sa

revision = "b7c4a91d2e60"
down_revision = "863a30186b1e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_runs",
        sa.Column("celery_task_id", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_workflow_runs_celery_task_id",
        "workflow_runs",
        ["celery_task_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_workflow_runs_celery_task_id", table_name="workflow_runs")
    op.drop_column("workflow_runs", "celery_task_id")
