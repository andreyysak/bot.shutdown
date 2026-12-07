"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-12-07 20:13:11.201165

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = '0001'
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
  """Upgrade schema."""
  op.create_table(
    'cities',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=32), nullable=False),
    sa.Column('name', sa.String(length=64), nullable=False),
    sa.Column('provider_key', sa.String(length=32), nullable=False),
    sa.Column('timezone', sa.String(length=64), server_default='Europe/Kyiv', nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cities')),
    sa.UniqueConstraint('slug', name=op.f('uq_cities_slug')),
  )
  op.create_table(
    'users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('telegram_id', sa.BigInteger(), nullable=False),
    sa.Column('username', sa.String(length=64), nullable=True),
    sa.Column('first_name', sa.String(length=255), nullable=True),
    sa.Column('is_bot_blocked', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', mysql.DATETIME(fsp=6), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('telegram_id', name=op.f('uq_users_telegram_id')),
  )
  op.create_table(
    'fetch_log',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('started_at', mysql.DATETIME(fsp=6), nullable=False),
    sa.Column(
      'status',
      sa.Enum('ok', 'unchanged', 'error', name='fetchstatus', native_enum=False, length=32),
      nullable=False,
    ),
    sa.Column('error', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(
      ['city_id'], ['cities.id'], name=op.f('fk_fetch_log_city_id_cities'), ondelete='CASCADE'
    ),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_fetch_log')),
  )
  op.create_index(
    op.f('ix_fetch_log_city_id_started_at'), 'fetch_log', ['city_id', 'started_at'], unique=False
  )
  op.create_table(
    'queues',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=16), nullable=False),
    sa.ForeignKeyConstraint(
      ['city_id'], ['cities.id'], name=op.f('fk_queues_city_id_cities'), ondelete='CASCADE'
    ),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_queues')),
    sa.UniqueConstraint('city_id', 'code', name=op.f('uq_queues_city_id_code')),
  )
  op.create_table(
    'schedules',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('date', sa.Date(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('source_url', sa.String(length=512), nullable=False),
    sa.Column('raw_text', sa.Text().with_variant(mysql.MEDIUMTEXT(), 'mysql'), nullable=False),
    sa.Column('fetched_at', mysql.DATETIME(fsp=6), nullable=False),
    sa.ForeignKeyConstraint(
      ['city_id'], ['cities.id'], name=op.f('fk_schedules_city_id_cities'), ondelete='CASCADE'
    ),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_schedules')),
    sa.UniqueConstraint(
      'city_id', 'date', 'version', name=op.f('uq_schedules_city_id_date_version')
    ),
  )
  op.create_table(
    'schedule_intervals',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('schedule_id', sa.Integer(), nullable=False),
    sa.Column('queue_id', sa.Integer(), nullable=False),
    sa.Column('start_minute', sa.SmallInteger(), nullable=False),
    sa.Column('end_minute', sa.SmallInteger(), nullable=False),
    sa.CheckConstraint(
      'start_minute >= 0 AND start_minute < end_minute AND end_minute <= 1440',
      name=op.f('ck_schedule_intervals_minutes_range'),
    ),
    sa.ForeignKeyConstraint(
      ['queue_id'],
      ['queues.id'],
      name=op.f('fk_schedule_intervals_queue_id_queues'),
      ondelete='CASCADE',
    ),
    sa.ForeignKeyConstraint(
      ['schedule_id'],
      ['schedules.id'],
      name=op.f('fk_schedule_intervals_schedule_id_schedules'),
      ondelete='CASCADE',
    ),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_schedule_intervals')),
  )
  op.create_index(
    op.f('ix_schedule_intervals_schedule_id_queue_id'),
    'schedule_intervals',
    ['schedule_id', 'queue_id'],
    unique=False,
  )
  op.create_table(
    'subscriptions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('queue_id', sa.Integer(), nullable=False),
    sa.Column('label', sa.String(length=64), nullable=True),
    sa.Column('notify_changes', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('remind_minutes', sa.SmallInteger(), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), nullable=False),
    sa.ForeignKeyConstraint(
      ['queue_id'], ['queues.id'], name=op.f('fk_subscriptions_queue_id_queues'), ondelete='CASCADE'
    ),
    sa.ForeignKeyConstraint(
      ['user_id'], ['users.id'], name=op.f('fk_subscriptions_user_id_users'), ondelete='CASCADE'
    ),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_subscriptions')),
    sa.UniqueConstraint('user_id', 'queue_id', name=op.f('uq_subscriptions_user_id_queue_id')),
  )
  op.create_index(op.f('ix_subscriptions_queue_id'), 'subscriptions', ['queue_id'], unique=False)
  op.create_table(
    'notifications',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('subscription_id', sa.Integer(), nullable=False),
    sa.Column(
      'kind',
      sa.Enum(
        'schedule_changed', 'reminder', name='notificationkind', native_enum=False, length=32
      ),
      nullable=False,
    ),
    sa.Column('dedup_key', sa.String(length=255), nullable=False),
    sa.Column(
      'status',
      sa.Enum('pending', 'sent', 'failed', name='notificationstatus', native_enum=False, length=32),
      nullable=False,
    ),
    sa.Column('payload', sa.JSON(), nullable=False),
    sa.Column('created_at', mysql.DATETIME(fsp=6), nullable=False),
    sa.Column('sent_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.ForeignKeyConstraint(
      ['subscription_id'],
      ['subscriptions.id'],
      name=op.f('fk_notifications_subscription_id_subscriptions'),
      ondelete='CASCADE',
    ),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notifications')),
    sa.UniqueConstraint('dedup_key', name=op.f('uq_notifications_dedup_key')),
  )
  op.create_index(
    op.f('ix_notifications_status_created_at'),
    'notifications',
    ['status', 'created_at'],
    unique=False,
  )
  op.create_index(
    op.f('ix_notifications_subscription_id'), 'notifications', ['subscription_id'], unique=False
  )


def downgrade() -> None:
  """Downgrade schema."""
  # Індекси видаляються разом з таблицями
  op.drop_table('notifications')
  op.drop_table('subscriptions')
  op.drop_table('schedule_intervals')
  op.drop_table('schedules')
  op.drop_table('queues')
  op.drop_table('fetch_log')
  op.drop_table('users')
  op.drop_table('cities')
