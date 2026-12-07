from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parent.parent


class DatabaseTestSettings(BaseSettings):
  model_config = SettingsConfigDict(
    env_file=ROOT / '.env', env_file_encoding='utf-8', env_ignore_empty=True, extra='ignore'
  )

  test_database_url: SecretStr | None = None


@pytest.fixture(scope='session')
def database_url() -> str:
  secret = DatabaseTestSettings().test_database_url
  if secret is None:
    pytest.skip('TEST_DATABASE_URL не задано, тести з базою пропущено')
  url = secret.get_secret_value()
  # Тести видаляють усі таблиці, тож дозволяємо лише окрему тестову базу
  database = make_url(url).database or ''
  if not database.endswith('_test'):
    pytest.fail(f'TEST_DATABASE_URL має вказувати на базу з суфіксом _test, а не {database!r}')
  return url


@pytest.fixture(scope='session')
def alembic_config(database_url: str) -> Config:
  config = Config(ROOT / 'alembic.ini')
  config.attributes['database_url'] = database_url
  config.attributes['configure_logger'] = False
  return config


@pytest.fixture(scope='session')
def migrated_database(alembic_config: Config) -> None:
  # Починаємо з чистої схеми, навіть якщо попередній запуск обірвався
  command.downgrade(alembic_config, 'base')
  command.upgrade(alembic_config, 'head')


@pytest.fixture
async def engine(database_url: str, migrated_database: None) -> AsyncIterator[AsyncEngine]:
  engine = create_async_engine(database_url, poolclass=NullPool)
  yield engine
  await engine.dispose()


@pytest.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
  """Сесія всередині транзакції, яку відкочуємо після тесту.

  commit() у коді фіксує лише savepoint, тому тести не залишають даних у базі.
  """
  async with engine.connect() as connection:
    transaction = await connection.begin()
    session = AsyncSession(
      bind=connection, join_transaction_mode='create_savepoint', expire_on_commit=False
    )
    try:
      yield session
    finally:
      await session.close()
      await transaction.rollback()
