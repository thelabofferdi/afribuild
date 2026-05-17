"""scope_contribution_idempotency

Revision ID: e6f7a8b9c0d1
Revises: e5f6a7b8c9d0
Create Date: 2026-05-15 09:20:00.000000

"""

from typing import Sequence, Union

from alembic import op


revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_contributions_idempotency_key", table_name="contributions")
    op.create_index("ix_contributions_idempotency_key", "contributions", ["idempotency_key"], unique=False)
    op.create_unique_constraint(
        "uq_contributions_author_idempotency_key",
        "contributions",
        ["author_id", "idempotency_key"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_contributions_author_idempotency_key", "contributions", type_="unique")
    op.drop_index("ix_contributions_idempotency_key", table_name="contributions")
    op.create_index("ix_contributions_idempotency_key", "contributions", ["idempotency_key"], unique=True)
