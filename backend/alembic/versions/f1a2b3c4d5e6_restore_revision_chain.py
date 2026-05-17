"""restore_revision_chain

Revision ID: f1a2b3c4d5e6
Revises: c3d4e5f6a7b8
Create Date: 2026-04-20 01:30:00.000000

This revision restores the Alembic chain for databases that were already
stamped at ``f1a2b3c4d5e6`` before this repository snapshot was cleaned up.
The schema state is intentionally left unchanged here because the tracked
revisions leading up to this point already describe the current baseline.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
