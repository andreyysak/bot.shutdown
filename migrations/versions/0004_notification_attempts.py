"""notification attempts

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-07 20:47:42.745221

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0004'
down_revision: str | Sequence[str] | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
  """Upgrade schema."""
  op.add_column(
    'notifications', sa.Column('attempts', sa.SmallInteger(), server_default='0', nullable=False)
  )


def downgrade() -> None:
  """Downgrade schema."""
  op.drop_column('notifications', 'attempts')
