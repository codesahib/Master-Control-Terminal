"""Add historical opening investments without affecting contribution room.

Revision ID: 20261030_0012
Revises: 20261010_0011
"""

from alembic import op

revision = "20261030_0012"
down_revision = "20261010_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TYPE transactiontype ADD VALUE IF NOT EXISTS 'opening_position'")


def downgrade() -> None:
    # PostgreSQL enum values cannot be removed without rebuilding the type.
    pass
