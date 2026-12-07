import asyncio
import logging
import signal
import sys

import httpx
from pydantic import ValidationError

from bot.config import Settings
from bot.db.engine import check_connection, create_engine, create_session_factory
from bot.log import setup_logging
from bot.services.notifications import enqueue_schedule_events
from bot.services.refresh import ScheduleRefresher
from bot.telegram.admin import TelegramAdminNotifier
from bot.telegram.app import create_bot, create_dispatcher, set_commands
from bot.telegram.sender import NotificationSender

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

    session_factory = create_session_factory(engine)
    bot = create_bot(settings.bot_token.get_secret_value())
    dispatcher = create_dispatcher(session_factory)

    async with httpx.AsyncClient() as http, bot:
      refresher = ScheduleRefresher(
        session_factory,
        http,
        TelegramAdminNotifier(bot, settings.admin_ids),
        interval=settings.fetch_interval_seconds,
        alert_after_failures=settings.alert_after_failures,
        on_events=enqueue_schedule_events,
      )
      sender = NotificationSender(session_factory, bot)
      await set_commands(bot)
      await bot.delete_webhook()

      async with asyncio.TaskGroup() as group:
        group.create_task(refresher.run(stop), name='refresh')
        group.create_task(sender.run(stop), name='notifications')
        polling = group.create_task(
          dispatcher.start_polling(
            bot,
            handle_signals=False,
            close_bot_session=False,
            allowed_updates=dispatcher.resolve_used_update_types(),
          ),
          name='polling',
        )
        await stop.wait()
        try:
          await dispatcher.stop_polling()
        except RuntimeError:
          # Сигнал прийшов раніше, ніж polling встиг стартувати
          polling.cancel()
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
