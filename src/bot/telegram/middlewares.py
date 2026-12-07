import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject
from aiogram.types import User as TelegramUser
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bot.db.repositories import users
from bot.telegram import texts

Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]


class DbSessionMiddleware(BaseMiddleware):
  """Відкриває сесію з транзакцією на кожен update: коміт після обробки, відкат при помилці."""

  def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
    self.session_factory = session_factory

  async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
    async with self.session_factory() as session, session.begin():
      data['session'] = session
      return await handler(event, data)


class UserMiddleware(BaseMiddleware):
  """Створює чи оновлює користувача, який написав боту, і передає його в handler як `user`."""

  async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
    sender: TelegramUser | None = data.get('event_from_user')
    if sender is not None and not sender.is_bot:
      session: AsyncSession = data['session']
      data['user'] = await users.upsert_user(session, sender.id, sender.username, sender.first_name)
    return await handler(event, data)


class ThrottlingMiddleware(BaseMiddleware):
  """Пропускає не більше одного повідомлення чи натискання від користувача за rate секунд."""

  def __init__(self, rate: float = 0.5, clock: Callable[[], float] = time.monotonic) -> None:
    self.rate = rate
    self.clock = clock
    self._last_seen: dict[int, float] = {}

  async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
    sender: TelegramUser | None = data.get('event_from_user')
    if sender is None or self.rate <= 0:
      return await handler(event, data)

    now = self.clock()
    last = self._last_seen.get(sender.id)
    if last is not None and now - last < self.rate:
      if isinstance(event, CallbackQuery):
        await event.answer(texts.TOO_MANY_REQUESTS)
      return None

    self._last_seen[sender.id] = now
    if len(self._last_seen) > 10_000:
      # Не тримаємо в пам'яті давно неактивних користувачів
      cutoff = now - self.rate
      self._last_seen = {k: v for k, v in self._last_seen.items() if v >= cutoff}
    return await handler(event, data)
