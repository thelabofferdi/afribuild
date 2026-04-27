"""feedback_uniqueness_and_feed_index

Revision ID: 1f3d3e0f5f4d
Revises: 0d3123ee0650
Create Date: 2026-04-18 21:45:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "1f3d3e0f5f4d"
down_revision: Union[str, Sequence[str], None] = "0d3123ee0650"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        """
        WITH ranked AS (
            SELECT
                id,
                row_number() OVER (
                    PARTITION BY contribution_id, user_id
                    ORDER BY created_at DESC, id DESC
                ) AS rn
            FROM feedback_events
        )
        DELETE FROM feedback_events f
        USING ranked r
        WHERE f.id = r.id
          AND r.rn > 1
        """
    )

    op.create_unique_constraint(
        "uq_feedback_events_contribution_user",
        "feedback_events",
        ["contribution_id", "user_id"],
    )
    op.create_index("ix_feedback_events_user_id", "feedback_events", ["user_id"], unique=False)
    op.create_index(
        "ix_contributions_feed_sort",
        "contributions",
        ["status", "published_at", "id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_contributions_feed_sort", table_name="contributions")
    op.drop_index("ix_feedback_events_user_id", table_name="feedback_events")
    op.drop_constraint("uq_feedback_events_contribution_user", "feedback_events", type_="unique")
