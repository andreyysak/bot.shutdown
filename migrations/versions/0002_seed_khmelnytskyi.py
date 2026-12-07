"""seed khmelnytskyi

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-07

Місто Хмельницький і його підчерги. Кожне нове місто додається такою ж data-міграцією.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0002'
down_revision: str | Sequence[str] | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CITY_SLUG = 'khmelnytskyi'
QUEUE_CODES = [f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2)]

# Окремі легкі описи таблиць, щоб міграція не залежала від моделей застосунку
cities = sa.table(
  'cities',
  sa.column('id', sa.Integer),
  sa.column('slug', sa.String),
  sa.column('name', sa.String),
  sa.column('provider_key', sa.String),
  sa.column('timezone', sa.String),
  sa.column('is_active', sa.Boolean),
)
queues = sa.table(
  'queues',
  sa.column('city_id', sa.Integer),
  sa.column('code', sa.String),
)


def upgrade() -> None:
  op.bulk_insert(
    cities,
    [
      {
        'slug': CITY_SLUG,
        'name': 'Хмельницький',
        'provider_key': 'hoe',
        'timezone': 'Europe/Kyiv',
        'is_active': True,
      }
    ],
  )
  city_id = op.get_bind().scalar(sa.select(cities.c.id).where(cities.c.slug == CITY_SLUG))
  op.bulk_insert(queues, [{'city_id': city_id, 'code': code} for code in QUEUE_CODES])


def downgrade() -> None:
  # Підчерги та все, що на них посилається, видаляються каскадом
  op.execute(cities.delete().where(cities.c.slug == CITY_SLUG))
