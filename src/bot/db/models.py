import datetime as dt
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
  JSON,
  BigInteger,
  Boolean,
  CheckConstraint,
  Date,
  Enum,
  ForeignKey,
  Index,
  SmallInteger,
  String,
  Text,
  UniqueConstraint,
  false,
  true,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column, relationship

from bot.db.base import Base, UtcDateTime, utcnow

MINUTES_IN_DAY = 1440


def _str_enum(enum: type[StrEnum]) -> Enum:
  # Зберігаємо значення (а не імена) як VARCHAR, без нативного ENUM MySQL
  return Enum(
    enum,
    native_enum=False,
    length=32,
    values_callable=lambda members: [m.value for m in members],
  )


class FetchStatus(StrEnum):
  OK = 'ok'
  UNCHANGED = 'unchanged'
  ERROR = 'error'


class NotificationKind(StrEnum):
  SCHEDULE_CHANGED = 'schedule_changed'
  SCHEDULE_PUBLISHED = 'schedule_published'
  REMINDER = 'reminder'


class NotificationStatus(StrEnum):
  PENDING = 'pending'
  SENT = 'sent'
  FAILED = 'failed'
  # Не надіслано свідомо: дата минула, є новіша версія, сповіщення вимкнено тощо
  SKIPPED = 'skipped'


class City(Base):
  __tablename__ = 'cities'

  id: Mapped[int] = mapped_column(primary_key=True)
  slug: Mapped[str] = mapped_column(String(32), unique=True)
  name: Mapped[str] = mapped_column(String(64))
  provider_key: Mapped[str] = mapped_column(String(32))
  timezone: Mapped[str] = mapped_column(String(64), server_default='Europe/Kyiv')
  is_active: Mapped[bool] = mapped_column(Boolean, server_default=true())

  queues: Mapped[list['Queue']] = relationship(
    back_populates='city', order_by='Queue.code', lazy='raise'
  )


class Queue(Base):
  """Підчерга відключень міста, наприклад «1.1»."""

  __tablename__ = 'queues'
  __table_args__ = (UniqueConstraint('city_id', 'code'),)

  id: Mapped[int] = mapped_column(primary_key=True)
  city_id: Mapped[int] = mapped_column(ForeignKey('cities.id', ondelete='CASCADE'))
  code: Mapped[str] = mapped_column(String(16))

  city: Mapped[City] = relationship(back_populates='queues', lazy='raise')


class User(Base):
  __tablename__ = 'users'

  id: Mapped[int] = mapped_column(primary_key=True)
  telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
  username: Mapped[str | None] = mapped_column(String(64))
  first_name: Mapped[str | None] = mapped_column(String(255))
  is_bot_blocked: Mapped[bool] = mapped_column(Boolean, server_default=false())
  # Нічні повідомлення (23:00–07:00 за часом міста) надходять без звуку
  quiet_hours: Mapped[bool] = mapped_column(Boolean, server_default=true())
  created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

  subscriptions: Mapped[list['Subscription']] = relationship(
    back_populates='user', passive_deletes=True, lazy='raise'
  )


class Subscription(Base):
  """Підписка користувача на підчергу. Їх може бути кілька на одного користувача."""

  __tablename__ = 'subscriptions'
  __table_args__ = (UniqueConstraint('user_id', 'queue_id'),)

  id: Mapped[int] = mapped_column(primary_key=True)
  user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
  queue_id: Mapped[int] = mapped_column(ForeignKey('queues.id', ondelete='CASCADE'), index=True)
  label: Mapped[str | None] = mapped_column(String(64))
  notify_changes: Mapped[bool] = mapped_column(Boolean, server_default=true())
  # За скільки хвилин нагадувати перед зміною стану; None означає без нагадувань
  remind_minutes: Mapped[int | None] = mapped_column(SmallInteger)
  created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

  user: Mapped[User] = relationship(back_populates='subscriptions', lazy='raise')
  queue: Mapped[Queue] = relationship(lazy='raise')


class Schedule(Base):
  """Версія графіка міста на одну дату. Нова версія з'являється лише коли дані змінились."""

  __tablename__ = 'schedules'
  __table_args__ = (UniqueConstraint('city_id', 'date', 'version'),)

  id: Mapped[int] = mapped_column(primary_key=True)
  city_id: Mapped[int] = mapped_column(ForeignKey('cities.id', ondelete='CASCADE'))
  # Дата в часовому поясі міста
  date: Mapped[dt.date] = mapped_column(Date)
  version: Mapped[int] = mapped_column()
  content_hash: Mapped[str] = mapped_column(String(64))
  source_url: Mapped[str] = mapped_column(String(512))
  raw_text: Mapped[str] = mapped_column(Text().with_variant(mysql.MEDIUMTEXT(), 'mysql'))
  fetched_at: Mapped[datetime] = mapped_column(UtcDateTime)

  intervals: Mapped[list['ScheduleInterval']] = relationship(
    back_populates='schedule',
    cascade='all, delete-orphan',
    passive_deletes=True,
    order_by=lambda: [ScheduleInterval.queue_id, ScheduleInterval.start_minute],
    lazy='raise',
  )


class ScheduleInterval(Base):
  """Інтервал відключення: хвилини від початку доби (0–1440) в часовому поясі міста."""

  __tablename__ = 'schedule_intervals'
  __table_args__ = (
    CheckConstraint(
      f'start_minute >= 0 AND start_minute < end_minute AND end_minute <= {MINUTES_IN_DAY}',
      name='minutes_range',
    ),
    Index(None, 'schedule_id', 'queue_id'),
  )

  id: Mapped[int] = mapped_column(primary_key=True)
  schedule_id: Mapped[int] = mapped_column(ForeignKey('schedules.id', ondelete='CASCADE'))
  queue_id: Mapped[int] = mapped_column(ForeignKey('queues.id', ondelete='CASCADE'))
  start_minute: Mapped[int] = mapped_column(SmallInteger)
  end_minute: Mapped[int] = mapped_column(SmallInteger)

  schedule: Mapped[Schedule] = relationship(back_populates='intervals', lazy='raise')


class FetchLog(Base):
  __tablename__ = 'fetch_log'
  __table_args__ = (Index(None, 'city_id', 'started_at'),)

  id: Mapped[int] = mapped_column(primary_key=True)
  city_id: Mapped[int] = mapped_column(ForeignKey('cities.id', ondelete='CASCADE'))
  started_at: Mapped[datetime] = mapped_column(UtcDateTime)
  status: Mapped[FetchStatus] = mapped_column(_str_enum(FetchStatus))
  error: Mapped[str | None] = mapped_column(Text)


class Notification(Base):
  """Вихідне повідомлення (outbox). dedup_key не дає надіслати те саме двічі після рестарту."""

  __tablename__ = 'notifications'
  __table_args__ = (Index(None, 'status', 'created_at'),)

  id: Mapped[int] = mapped_column(primary_key=True)
  subscription_id: Mapped[int] = mapped_column(
    ForeignKey('subscriptions.id', ondelete='CASCADE'), index=True
  )
  kind: Mapped[NotificationKind] = mapped_column(_str_enum(NotificationKind))
  dedup_key: Mapped[str] = mapped_column(String(255), unique=True)
  status: Mapped[NotificationStatus] = mapped_column(
    _str_enum(NotificationStatus), default=NotificationStatus.PENDING
  )
  payload: Mapped[dict[str, Any]] = mapped_column(JSON)
  attempts: Mapped[int] = mapped_column(SmallInteger, server_default='0')
  created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
  sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

  subscription: Mapped[Subscription] = relationship(lazy='raise')
