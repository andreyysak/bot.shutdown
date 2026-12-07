from sqlalchemy import delete, select, update
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import User


async def upsert_user(
  session: AsyncSession, telegram_id: int, username: str | None, first_name: str | None
) -> User:
  """Створює користувача або оновлює його імена. Користувач, що пише боту, його не блокує."""
  statement = insert(User).values(
    telegram_id=telegram_id, username=username, first_name=first_name, is_bot_blocked=False
  )
  statement = statement.on_duplicate_key_update(
    username=statement.inserted.username,
    first_name=statement.inserted.first_name,
    is_bot_blocked=False,
  )
  await session.execute(statement)

  user = await session.scalar(
    select(User).where(User.telegram_id == telegram_id).execution_options(populate_existing=True)
  )
  assert user is not None
  return user


async def get_user(session: AsyncSession, telegram_id: int) -> User | None:
  return await session.scalar(select(User).where(User.telegram_id == telegram_id))


async def set_bot_blocked(session: AsyncSession, telegram_id: int, blocked: bool) -> None:
  await session.execute(
    update(User).where(User.telegram_id == telegram_id).values(is_bot_blocked=blocked)
  )


async def delete_user(session: AsyncSession, telegram_id: int) -> None:
  """Видаляє користувача разом з підписками та сповіщеннями (каскадом у БД)."""
  await session.execute(delete(User).where(User.telegram_id == telegram_id))
