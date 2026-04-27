"""ai_assistant_dedupe_and_place_missions

Revision ID: 7d9a2cbe34f1
Revises: 4f2c9d8e6b11, e4f2b9a1c7d3
Create Date: 2026-04-21 11:20:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "7d9a2cbe34f1"
down_revision: Union[str, Sequence[str], None] = ("4f2c9d8e6b11", "e4f2b9a1c7d3")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "contribution_embeddings_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contribution_id", sa.Uuid(), nullable=False),
        sa.Column("embedding_dim", sa.Integer(), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=False),
        sa.Column("source_text", sa.String(length=2500), nullable=False),
        sa.Column("text_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["contribution_id"], ["contributions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("contribution_id", name="uq_contribution_embeddings_v1_contribution_id"),
    )
    op.create_index(
        "ix_contribution_embeddings_v1_contribution_id",
        "contribution_embeddings_v1",
        ["contribution_id"],
        unique=False,
    )
    op.create_index(
        "ix_contribution_embeddings_v1_text_hash",
        "contribution_embeddings_v1",
        ["text_hash"],
        unique=False,
    )

    op.create_table(
        "place_contribution_missions_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("place_id", sa.String(length=120), nullable=False),
        sa.Column("place_name", sa.String(length=500), nullable=False),
        sa.Column("place_snapshot", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("required_images", sa.Integer(), nullable=False),
        sa.Column("uploaded_media_refs", sa.JSON(), nullable=False),
        sa.Column("contribution_id", sa.Uuid(), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["contribution_id"], ["contributions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "place_id", name="uq_place_contribution_missions_v1_user_place"),
    )
    op.create_index(
        "ix_place_contribution_missions_v1_user_id",
        "place_contribution_missions_v1",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_place_contribution_missions_v1_place_id",
        "place_contribution_missions_v1",
        ["place_id"],
        unique=False,
    )
    op.create_index(
        "ix_place_contribution_missions_v1_status",
        "place_contribution_missions_v1",
        ["status"],
        unique=False,
    )
    op.create_index(
        "ix_place_contribution_missions_v1_contribution_id",
        "place_contribution_missions_v1",
        ["contribution_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_place_contribution_missions_v1_contribution_id",
        table_name="place_contribution_missions_v1",
    )
    op.drop_index("ix_place_contribution_missions_v1_status", table_name="place_contribution_missions_v1")
    op.drop_index("ix_place_contribution_missions_v1_place_id", table_name="place_contribution_missions_v1")
    op.drop_index("ix_place_contribution_missions_v1_user_id", table_name="place_contribution_missions_v1")
    op.drop_table("place_contribution_missions_v1")

    op.drop_index("ix_contribution_embeddings_v1_text_hash", table_name="contribution_embeddings_v1")
    op.drop_index("ix_contribution_embeddings_v1_contribution_id", table_name="contribution_embeddings_v1")
    op.drop_table("contribution_embeddings_v1")
