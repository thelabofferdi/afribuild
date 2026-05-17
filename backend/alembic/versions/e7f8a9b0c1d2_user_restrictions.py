"""user_restrictions

Revision ID: e7f8a9b0c1d2
Revises: e6f7a8b9c0d1
Create Date: 2026-05-16 16:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e7f8a9b0c1d2"
down_revision: Union[str, Sequence[str], None] = "e6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_restrictions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("reason_code", sa.String(length=100), nullable=False),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lifted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lifted_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["lifted_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_restrictions_user_id", "user_restrictions", ["user_id"], unique=False)
    op.create_index("ix_user_restrictions_reason_code", "user_restrictions", ["reason_code"], unique=False)
    op.create_index("ix_user_restrictions_source", "user_restrictions", ["source"], unique=False)
    op.create_index("ix_user_restrictions_starts_at", "user_restrictions", ["starts_at"], unique=False)
    op.create_index("ix_user_restrictions_expires_at", "user_restrictions", ["expires_at"], unique=False)
    op.create_index("ix_user_restrictions_lifted_at", "user_restrictions", ["lifted_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_user_restrictions_lifted_at", table_name="user_restrictions")
    op.drop_index("ix_user_restrictions_expires_at", table_name="user_restrictions")
    op.drop_index("ix_user_restrictions_starts_at", table_name="user_restrictions")
    op.drop_index("ix_user_restrictions_source", table_name="user_restrictions")
    op.drop_index("ix_user_restrictions_reason_code", table_name="user_restrictions")
    op.drop_index("ix_user_restrictions_user_id", table_name="user_restrictions")
    op.drop_table("user_restrictions")
