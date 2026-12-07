"""Постановка сповіщень про графік у чергу (outbox). Надсилає їх telegram/sender.py.

Ключ дедуплікації: підписка, дата, версія й тип, тож після рестарту те саме не повториться.
Якщо попереднє сповіщення про цю дату ще не надіслане, нове його замінює: «Було» береться
з того, що користувач бачив востаннє, а повернення до старого графіка не дає зайвого повідомлення.
"""

import datetime as dt
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import NotificationKind, NotificationStatus
from bot.db.repositories import cities, notifications, subscriptions
from bot.domain.schedule import Interval
from bot.services.schedules import ScheduleChanged
from bot.services.views import city_today

logger = logging.getLogger(__name__)


def key_prefix(subscription_id: int, date: dt.date) -> str:
  return f'schedule:{subscription_id}:{date.isoformat()}:'


def dedup_key(subscription_id: int, date: dt.date, version: int, kind: NotificationKind) -> str:
  return f'{key_prefix(subscription_id, date)}v{version}:{kind.value}'


def _pairs(intervals: list[Interval] | None) -> list[list[int]] | None:
  if intervals is None:
    return None
  return [[i.start_minute, i.end_minute] for i in sorted(intervals)]


def payload_intervals(value: Any) -> list[Interval] | None:
  if value is None:
    return None
  return [Interval(int(start), int(end)) for start, end in value]


async def enqueue_schedule_events(
  session: AsyncSession, events: list[ScheduleChanged], now: dt.datetime | None = None
) -> int:
  """Сповіщення для підписників змінених підчерг. Повертає кількість нових записів у черзі."""
  added = 0
  for event in events:
    city = await cities.get_city(session, event.city_id)
    if city is None or event.date < city_today(city, now):
      continue
    queues = {queue.id: queue.code for queue in await cities.list_queues(session, city.id)}
    if event.is_new_date:
      # Новий графік цікавий усім підписникам міста, навіть без відключень у їхній підчерзі
      codes = set(queues.values())
    else:
      codes = set(event.queue_codes)
    queue_ids = [queue_id for queue_id, code in queues.items() if code in codes]

    for item in await subscriptions.list_change_subscribers(session, queue_ids):
      code = queues[item.queue_id]
      kind = (
        NotificationKind.SCHEDULE_PUBLISHED
        if event.is_new_date
        else NotificationKind.SCHEDULE_CHANGED
      )
      previous: list[Interval] | None = (
        None if event.previous is None else event.previous.get(code, [])
      )

      pending = await notifications.find_pending_notification(
        session, key_prefix(item.id, event.date)
      )
      if pending is not None and int(pending.payload['version']) >= event.version:
        continue  # ця або новіша версія вже в черзі (повторна обробка тих самих подій)
      if pending is not None:
        await notifications.mark_notification(session, pending.id, NotificationStatus.SKIPPED)
        if pending.kind is NotificationKind.SCHEDULE_PUBLISHED:
          # Користувач ще не бачив графік на цю дату взагалі
          kind, previous = NotificationKind.SCHEDULE_PUBLISHED, None
        else:
          previous = payload_intervals(pending.payload.get('previous'))
          current = event.current.get(code, []) if event.current is not None else None
          if previous is not None and current is not None and sorted(previous) == sorted(current):
            continue  # повернулись до того, що користувач уже бачив

      payload = {
        'date': event.date.isoformat(),
        'version': event.version,
        'schedule_id': event.schedule_id,
        'previous': _pairs(previous),
      }
      key = dedup_key(item.id, event.date, event.version, kind)
      if await notifications.enqueue_notification(session, item.id, kind, key, payload):
        added += 1
  if added:
    logger.info('У чергу поставлено сповіщень: %s', added)
  return added
