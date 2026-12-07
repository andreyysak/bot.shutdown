import asyncio
from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import bot.db.models  # noqa: F401  реєструє таблиці в Base.metadata
from bot.config import Settings
from bot.db.base import Base, UtcDateTime

config = context.config

# Тести передають власний URL і вимикають налаштування логування з alembic.ini
if config.config_file_name is not None and config.attributes.get('configure_logger', True):
  fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_url() -> str:
  # URL не зберігаємо в alembic.ini, щоб пароль не потрапив у git
  url = config.attributes.get('database_url')
  if url is None:
    url = Settings().database_url.get_secret_value()  # pyright: ignore[reportCallIssue]
  return str(url)


def render_item(type_: str, obj: Any, autogen_context: Any) -> str | bool:
  # Міграції не залежать від коду застосунку: UtcDateTime пишемо як звичайний DATETIME(6)
  if type_ == 'type' and isinstance(obj, UtcDateTime):
    autogen_context.imports.add('from sqlalchemy.dialects import mysql')
    return 'mysql.DATETIME(fsp=6)'
  return False


def run_migrations_offline() -> None:
  context.configure(
    url=get_url(),
    target_metadata=target_metadata,
    render_item=render_item,
    literal_binds=True,
    dialect_opts={'paramstyle': 'named'},
  )

  with context.begin_transaction():
    context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
  context.configure(
    connection=connection,
    target_metadata=target_metadata,
    render_item=render_item,
    compare_type=True,
  )

  with context.begin_transaction():
    context.run_migrations()


async def run_async_migrations() -> None:
  engine = create_async_engine(get_url(), poolclass=pool.NullPool)

  async with engine.connect() as connection:
    await connection.run_sync(do_run_migrations)

  await engine.dispose()


if context.is_offline_mode():
  run_migrations_offline()
else:
  asyncio.run(run_async_migrations())
