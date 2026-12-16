"""Persist a single human review decision per workflow patch."""

from alembic import op
import sqlalchemy as sa

revision = "c92d4e8a1f30"
down_revision = "b7c4a91d2e60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "human_review_decisions",
        sa.Column("workflow_id", sa.String(length=64), primary_key=True),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("patch_hash", sa.String(length=64), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("human_review_decisions")
