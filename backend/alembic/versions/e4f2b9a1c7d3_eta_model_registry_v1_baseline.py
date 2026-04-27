"""eta_model_registry_v1_baseline

Revision ID: e4f2b9a1c7d3
Revises: c1d7e8f4a2b0
Create Date: 2026-04-20 00:58:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e4f2b9a1c7d3"
down_revision: Union[str, Sequence[str], None] = "c1d7e8f4a2b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "eta_model_registry_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("model_version", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("artifact_path", sa.String(length=1024), nullable=False),
        sa.Column("metrics_path", sa.String(length=1024), nullable=True),
        sa.Column("feature_version", sa.String(length=20), nullable=False),
        sa.Column("run_id", sa.String(length=120), nullable=True),
        sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("supersedes_version", sa.String(length=80), nullable=True),
        sa.Column("rollback_target_version", sa.String(length=80), nullable=True),
        sa.Column("notes", sa.String(length=2000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('staging', 'canary', 'prod', 'archived')",
            name="ck_eta_model_registry_v1_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("model_version", name="uq_eta_model_registry_v1_model_version"),
    )
    op.create_index(
        "ix_eta_model_registry_v1_status",
        "eta_model_registry_v1",
        ["status"],
        unique=False,
    )
    op.create_index(
        "ix_eta_model_registry_v1_run_id",
        "eta_model_registry_v1",
        ["run_id"],
        unique=False,
    )
    op.create_index(
        "ix_eta_model_registry_v1_promoted_at",
        "eta_model_registry_v1",
        ["promoted_at"],
        unique=False,
    )
    op.create_index(
        "ix_eta_model_registry_v1_created_at",
        "eta_model_registry_v1",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_eta_model_registry_v1_created_at", table_name="eta_model_registry_v1")
    op.drop_index("ix_eta_model_registry_v1_promoted_at", table_name="eta_model_registry_v1")
    op.drop_index("ix_eta_model_registry_v1_run_id", table_name="eta_model_registry_v1")
    op.drop_index("ix_eta_model_registry_v1_status", table_name="eta_model_registry_v1")
    op.drop_table("eta_model_registry_v1")
