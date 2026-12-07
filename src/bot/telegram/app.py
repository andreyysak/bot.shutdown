"""Збирання Dispatcher: роутери, middleware, обробка помилок, меню команд."""

import logging

from aiogram import Bot, Dispatcher, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bot.telegram import texts
from bot.telegram.handlers import common, locations, manage, membership, schedule
from bot.telegram.middlewares import DbSessionMiddleware, ThrottlingMiddleware, UserMiddleware

logger = logging.getLogger(__name__)


def create_bot(token: str) -> Bot:
  return Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


def create_dispatcher(
  session_factory: async_sessionmaker[AsyncSession],
  *,
  throttle_rate: float = 0.5,
  routers: list[Router] | None = None,
) -> Dispatcher:
  """routers: додаткові роутери функцій; обробляються перед загальним fallback."""
  # Стан діалогів у пам'яті: після рестарту користувач просто почне дію заново
  dispatcher = Dispatcher(storage=MemoryStorage())

  dispatcher.update.outer_middleware(DbSessionMiddleware(session_factory))
  throttling = ThrottlingMiddleware(throttle_rate)
  for observer in (dispatcher.message, dispatcher.callback_query):
    observer.outer_middleware(throttling)
    observer.outer_middleware(UserMiddleware())

  dispatcher.include_routers(
    membership.create_router(),
    common.create_router(),
    locations.create_router(),
    manage.create_router(),
    schedule.create_router(),
    *(routers or []),
    common.create_fallback_router(),
  )
  dispatcher.errors.register(on_error)
  return dispatcher


async def on_error(event: ErrorEvent) -> bool:
  logger.exception('Помилка обробки update %s', event.update.update_id, exc_info=event.exception)
  update = event.update
  try:
    if update.message is not None:
      await update.message.answer(texts.ERROR)
    elif update.callback_query is not None:
      await update.callback_query.answer(texts.ERROR, show_alert=True)
  except Exception:
    logger.exception('Не вдалося повідомити користувача про помилку')
  return True


async def set_commands(bot: Bot) -> None:
  await bot.set_my_commands(
    [BotCommand(command=name, description=text) for name, text in texts.COMMANDS.items()]
  )
