"""make_contribution_author_id_nullable

Revision ID: 49ff711085fb
Revises: e7f8a9b0c1d2
Create Date: 2026-05-17 09:54:12.297278

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '49ff711085fb'
down_revision: Union[str, Sequence[str], None] = 'e7f8a9b0c1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Make author_id nullable to support anonymous contributions
    op.alter_column('contributions', 'author_id',
                    existing_type=sa.UUID(),
                    nullable=True)


def downgrade() -> None:
    """Downgrade schema."""
    # Revert author_id to non-nullable
    # Note: This will fail if there are anonymous contributions in the database
    op.alter_column('contributions', 'author_id',
                    existing_type=sa.UUID(),
                    nullable=False)
