from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
  AsyncEngine,
  AsyncSession,
  async_sessionmaker,
  create_async_engine,
)

from bot.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
  return create_async_engine(
    settings.database_url.get_secret_value(),
    pool_size=settings.db_pool_size,
    max_overflow=1,
    pool_pre_ping=True,
    pool_recycle=3600,
  )


async def check_connection(engine: AsyncEngine) -> None:
  async with engine.connect() as conn:
    await conn.execute(text('SELECT 1'))


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
  return async_sessionmaker(engine, expire_on_commit=False)
