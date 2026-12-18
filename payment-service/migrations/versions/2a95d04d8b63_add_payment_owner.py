"""Store the JWT subject for new payments and leave existing payments unassigned."""

import sqlalchemy as sa
from alembic import op

revision = "2a95d04d8b63"
down_revision = "91ab2e6f43c8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payment", sa.Column("owner_sub", sa.String(80), nullable=True))


def downgrade() -> None:
    op.drop_column("payment", "owner_sub")
