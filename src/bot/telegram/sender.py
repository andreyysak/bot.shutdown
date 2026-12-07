"""Відправник черги сповіщень: rate limit, повтори, TelegramRetryAfter, заблокований бот."""

import asyncio
import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import (
  TelegramBadRequest,
  TelegramForbiddenError,
  TelegramRetryAfter,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bot.db.base import utcnow
from bot.db.models import Notification, NotificationKind, NotificationStatus
from bot.db.repositories import notifications, users
from bot.domain.quiet import is_quiet_time
from bot.services.notifications import payload_intervals
from bot.services.views import build_card, city_today
from bot.telegram import texts
from bot.telegram.schedule_view import render_changes, render_day

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Outgoing:
  chat_id: int
  text: str
  silent: bool


class NotificationSender:
  """Читає pending-сповіщення з бази й надсилає їх не швидше за rate повідомлень на секунду.

  Telegram дозволяє близько 30 повідомлень/с, тож типовий rate=20 залишає запас.
  """

  def __init__(
    self,
    session_factory: async_sessionmaker[AsyncSession],
    bot: Bot,
    *,
    rate: float = 20,
    batch_size: int = 50,
    max_attempts: int = 5,
    idle: float = 5,
    clock: Callable[[], dt.datetime] = utcnow,
  ) -> None:
    self.session_factory = session_factory
    self.bot = bot
    self.interval = 1 / rate
    self.batch_size = batch_size
    self.max_attempts = max_attempts
    self.idle = idle
    self.clock = clock

  async def _prepare(self, session: AsyncSession, item: Notification) -> Outgoing | None:
    """Текст повідомлення або None, якщо надсилати вже не треба."""
    subscription = item.subscription
    user, queue = subscription.user, subscription.queue
    city = queue.city
    now = self.clock()
    today = city_today(city, now)
    date = dt.date.fromisoformat(item.payload['date'])
    # Застарілі дати, заблокований бот і вимкнені після постановки в чергу сповіщення
    if user.is_bot_blocked or date < today or not subscription.notify_changes:
      return None

    card = await build_card(session, city, queue.id, queue.code, subscription.label, date)
    if card.intervals is None:
      return None
    parts: list[str] = []
    if item.kind is NotificationKind.SCHEDULE_PUBLISHED:
      parts.append(texts.schedule_published(date, today))
    else:
      parts.append(texts.schedule_changed(date, today))
      parts.append(render_changes(payload_intervals(item.payload.get('previous')), card.intervals))
    parts.append(render_day(card, now))

    local = now.astimezone(ZoneInfo(city.timezone)).time()
    silent = user.quiet_hours and is_quiet_time(local)
    return Outgoing(user.telegram_id, '\n\n'.join(parts), silent)

  async def _finish(self, notification_id: int, status: NotificationStatus) -> None:
    async with self.session_factory() as session, session.begin():
      sent_at = self.clock() if status is NotificationStatus.SENT else None
      await notifications.mark_notification(session, notification_id, status, sent_at)

  async def _send_one(self, notification_id: int) -> bool:
    """Надсилає одне сповіщення. False означає: Telegram просить зачекати, решту відкласти."""
    async with self.session_factory() as session, session.begin():
      item = await notifications.get_notification_for_send(session, notification_id)
      if item is None or item.status is not NotificationStatus.PENDING:
        return True
      outgoing = await self._prepare(session, item)
      if outgoing is None:
        await notifications.mark_notification(session, item.id, NotificationStatus.SKIPPED)
        return True

    try:
      await self.bot.send_message(
        outgoing.chat_id, outgoing.text, disable_notification=outgoing.silent
      )
    except TelegramRetryAfter as error:
      logger.warning('Telegram просить зачекати %s с', error.retry_after)
      await asyncio.sleep(error.retry_after)
      return False
    except TelegramForbiddenError:
      # Користувач заблокував бота: більше йому не пишемо
      async with self.session_factory() as session, session.begin():
        await users.set_bot_blocked(session, outgoing.chat_id, True)
        await notifications.mark_notification(session, notification_id, NotificationStatus.FAILED)
      return True
    except TelegramBadRequest:
      logger.exception('Сповіщення %s відхилено Telegram', notification_id)
      await self._finish(notification_id, NotificationStatus.FAILED)
      return True
    except Exception:
      # Мережа чи збій Telegram: повторимо в наступному циклі, поки не вичерпано спроби
      logger.exception('Не вдалося надіслати сповіщення %s', notification_id)
      async with self.session_factory() as session, session.begin():
        attempts = await notifications.add_attempt(session, notification_id)
        if attempts >= self.max_attempts:
          await notifications.mark_notification(session, notification_id, NotificationStatus.FAILED)
      return True

    await self._finish(notification_id, NotificationStatus.SENT)
    return True

  async def send_pending(self) -> int:
    """Один прохід по черзі. Повертає кількість оброблених сповіщень."""
    async with self.session_factory() as session:
      pending = await notifications.list_pending_notifications(session, self.batch_size)
      ids = [item.id for item in pending]

    handled = 0
    for notification_id in ids:
      if not await self._send_one(notification_id):
        break
      handled += 1
      await asyncio.sleep(self.interval)
    return handled

  async def run(self, stop: asyncio.Event) -> None:
    while not stop.is_set():
      try:
        handled = await self.send_pending()
      except Exception:
        logger.exception('Помилка відправника сповіщень')
        handled = 0
      if handled < self.batch_size:
        try:
          await asyncio.wait_for(stop.wait(), self.idle)
        except TimeoutError:
          pass
