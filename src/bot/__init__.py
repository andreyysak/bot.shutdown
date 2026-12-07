import asyncio
import logging
import signal
import sys

import httpx
from aiogram import Bot
from pydantic import ValidationError

from bot.config import Settings
from bot.db.engine import check_connection, create_engine, create_session_factory
from bot.log import setup_logging
from bot.services.refresh import ScheduleRefresher
from bot.telegram.admin import TelegramAdminNotifier

logger = logging.getLogger(__name__)


def _stop_on_signals(stop: asyncio.Event) -> None:
  # systemd зупиняє сервіс через SIGTERM: завершуємо цикли й закриваємо з'єднання
  loop = asyncio.get_running_loop()
  for sig in (signal.SIGTERM, signal.SIGINT):
    loop.add_signal_handler(sig, stop.set)


async def run(settings: Settings) -> None:
  engine = create_engine(settings)
  try:
    await check_connection(engine)
    logger.info('Connection to database is successful')

    stop = asyncio.Event()
    _stop_on_signals(stop)

    async with httpx.AsyncClient() as http, Bot(settings.bot_token.get_secret_value()) as bot:
      refresher = ScheduleRefresher(
        create_session_factory(engine),
        http,
        TelegramAdminNotifier(bot, settings.admin_ids),
        interval=settings.fetch_interval_seconds,
        alert_after_failures=settings.alert_after_failures,
      )
      await refresher.run(stop)
    logger.info('Бот зупинено')
  finally:
    await engine.dispose()


def main() -> None:
  setup_logging()

  try:
    settings = Settings()  # pyright: ignore[reportCallIssue]
  except ValidationError as error:
    fields = ', '.join(str(e['loc'][0]).upper() for e in error.errors())
    logger.error('Помилка конфігурації, перевірте змінні: %s', fields)
    sys.exit(1)

  asyncio.run(run(settings))
