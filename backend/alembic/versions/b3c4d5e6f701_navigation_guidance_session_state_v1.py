"""navigation_guidance_session_state_v1

Revision ID: b3c4d5e6f701
Revises: 7d9a2cbe34f1
Create Date: 2026-04-22 03:28:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b3c4d5e6f701"
down_revision: Union[str, Sequence[str], None] = "7d9a2cbe34f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("navigation_sessions_v1", sa.Column("instructions_snapshot", sa.JSON(), nullable=True))
    op.add_column(
        "navigation_sessions_v1",
        sa.Column(
            "instructions_version",
            sa.String(length=32),
            nullable=False,
            server_default="v1_landmarks",
        ),
    )
    op.add_column(
        "navigation_sessions_v1",
        sa.Column(
            "instructions_source",
            sa.String(length=20),
            nullable=False,
            server_default="fallback",
        ),
    )
    op.add_column(
        "navigation_sessions_v1",
        sa.Column(
            "active_instruction_index",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column("navigation_sessions_v1", sa.Column("last_announced_instruction_index", sa.Integer(), nullable=True))
    op.add_column("navigation_sessions_v1", sa.Column("last_progress_distance_m", sa.Float(), nullable=True))
    op.add_column("navigation_sessions_v1", sa.Column("last_progress_at", sa.DateTime(timezone=True), nullable=True))

    op.alter_column("navigation_sessions_v1", "instructions_version", server_default=None)
    op.alter_column("navigation_sessions_v1", "instructions_source", server_default=None)
    op.alter_column("navigation_sessions_v1", "active_instruction_index", server_default=None)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("navigation_sessions_v1", "last_progress_at")
    op.drop_column("navigation_sessions_v1", "last_progress_distance_m")
    op.drop_column("navigation_sessions_v1", "last_announced_instruction_index")
    op.drop_column("navigation_sessions_v1", "active_instruction_index")
    op.drop_column("navigation_sessions_v1", "instructions_source")
    op.drop_column("navigation_sessions_v1", "instructions_version")
    op.drop_column("navigation_sessions_v1", "instructions_snapshot")
