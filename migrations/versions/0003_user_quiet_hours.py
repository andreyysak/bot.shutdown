"""user quiet hours

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-07 20:34:32.621382

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0003'
down_revision: str | Sequence[str] | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
  """Upgrade schema."""
  op.add_column(
    'users', sa.Column('quiet_hours', sa.Boolean(), server_default=sa.text('true'), nullable=False)
  )


def downgrade() -> None:
  """Downgrade schema."""
  op.drop_column('users', 'quiet_hours')
