"""add token breakdown to usage_events

Revision ID: 607d3730312e
Revises: bf51a199ac85
Create Date: 2026-12-02 09:24:56.717392

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '607d3730312e'
down_revision: Union[str, Sequence[str], None] = 'bf51a199ac85'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    for col in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens"):
        op.add_column(
            "usage_events",
            sa.Column(col, sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        )
    # Existing ai_tokens rows only ever recorded output tokens.
    op.execute("UPDATE usage_events SET output_tokens = quantity WHERE usage_type = 'ai_tokens'")
    op.create_check_constraint(
        "ck_usage_cached_lte_input", "usage_events", "cached_input_tokens <= input_tokens"
    )
    op.create_check_constraint(
        "ck_usage_tokens_nonneg",
        "usage_events",
        "input_tokens >= 0 AND cached_input_tokens >= 0 AND output_tokens >= 0 AND reasoning_tokens >= 0",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("ck_usage_tokens_nonneg", "usage_events", type_="check")
    op.drop_constraint("ck_usage_cached_lte_input", "usage_events", type_="check")
    for col in ("reasoning_tokens", "output_tokens", "cached_input_tokens", "input_tokens"):
        op.drop_column("usage_events", col)
