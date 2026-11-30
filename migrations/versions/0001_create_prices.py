"""Create the price observation table and query index.

Revision ID: 0001_create_prices
Revises:
"""

import sqlalchemy as sa
from alembic import op

# Alembic revision metadata; these are constants, not runtime resources.
revision = "0001_create_prices"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "prices",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("ticker", sa.String(length=7), nullable=False),
        sa.Column("price", sa.Numeric(), nullable=False),
        sa.Column("timestamp", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("ticker IN ('btc_usd', 'eth_usd')", name="ck_prices_ticker"),
        sa.CheckConstraint("price > 0 AND price < 'Infinity'::numeric", name="ck_prices_price"),
        sa.CheckConstraint("timestamp >= 0", name="ck_prices_timestamp"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ticker", "timestamp", name="uq_prices_ticker_timestamp"),
    )


def downgrade() -> None:
    op.drop_table("prices")
