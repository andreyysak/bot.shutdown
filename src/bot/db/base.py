from datetime import UTC, datetime

from sqlalchemy import DateTime, Dialect, MetaData
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator, TypeEngine

# Явні імена обмежень, щоб Alembic міг їх видаляти під час downgrade
NAMING_CONVENTION = {
  'ix': 'ix_%(table_name)s_%(column_0_N_name)s',
  'uq': 'uq_%(table_name)s_%(column_0_N_name)s',
  'ck': 'ck_%(table_name)s_%(constraint_name)s',
  'fk': 'fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s',
  'pk': 'pk_%(table_name)s',
}


class Base(DeclarativeBase):
  metadata = MetaData(naming_convention=NAMING_CONVENTION)


def utcnow() -> datetime:
  return datetime.now(UTC)


class UtcDateTime(TypeDecorator[datetime]):
  """Момент часу в UTC.

  MySQL DATETIME не зберігає часовий пояс, тому в базу пишемо naive UTC,
  а назад повертаємо aware datetime з tzinfo=UTC. Naive значення відхиляємо.
  """

  impl = DateTime
  cache_ok = True

  def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[datetime]:
    if dialect.name == 'mysql':
      return dialect.type_descriptor(mysql.DATETIME(fsp=6))
    return dialect.type_descriptor(DateTime())

  def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
    if value is None:
      return None
    if value.tzinfo is None:
      raise ValueError('Очікується datetime з часовим поясом')
    return value.astimezone(UTC).replace(tzinfo=None)

  def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
    if value is None:
      return None
    return value.replace(tzinfo=UTC)
