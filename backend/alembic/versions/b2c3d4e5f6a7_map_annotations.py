"""map annotations: collaborative road quality and accessibility

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-04-26 07:00:00.000000+00:00
"""
from alembic import op
import sqlalchemy as sa

revision = "b2c3d4e5f6a7"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "map_annotations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("author_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("annotation_type", sa.String(50), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("tags", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_map_annotations_author_id", "map_annotations", ["author_id"])
    op.create_index("ix_map_annotations_annotation_type", "map_annotations", ["annotation_type"])
    op.create_index("ix_map_annotations_created_at", "map_annotations", ["created_at"])

    op.create_table(
        "annotation_agreements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("annotation_id", sa.Uuid(), sa.ForeignKey("map_annotations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agrees", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("annotation_id", "user_id", name="uq_annotation_agreements_annotation_user"),
    )
    op.create_index("ix_annotation_agreements_annotation_id", "annotation_agreements", ["annotation_id"])
    op.create_index("ix_annotation_agreements_user_id", "annotation_agreements", ["user_id"])


def downgrade() -> None:
    op.drop_table("annotation_agreements")
    op.drop_table("map_annotations")
