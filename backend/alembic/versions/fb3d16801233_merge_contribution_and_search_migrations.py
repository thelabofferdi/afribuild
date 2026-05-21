"""merge_contribution_and_search_migrations

Revision ID: fb3d16801233
Revises: 49ff711085fb, f2a3b4c5d6e7
Create Date: 2026-05-21 18:11:48.931124

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fb3d16801233'
down_revision: Union[str, Sequence[str], None] = ('49ff711085fb', 'f2a3b4c5d6e7')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
