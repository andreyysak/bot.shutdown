"""Збереження графіків від провайдера: нова версія лише коли дані змінились."""

import datetime as dt
import logging
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.repositories import cities, schedules
from bot.db.repositories.schedules import IntervalRow
from bot.domain.diff import QueueDiff, content_hash, diff_schedules
from bot.domain.schedule import DaySchedule, Interval

logger = logging.getLogger(__name__)


class UnknownQueueError(Exception):
  """Провайдер повернув підчергу, якої немає в базі для цього міста."""


@dataclass(frozen=True, slots=True)
class ScheduleChanged:
  """Подія: графік міста на дату з'явився вперше (is_new_date) або змінився для підчерг changes."""

  city_id: int
  date: dt.date
  schedule_id: int
  version: int
  is_new_date: bool
  changes: dict[str, QueueDiff]
  # Інтервали попередньої версії по підчергах (для «Було → Стало»); None для нової дати
  previous: dict[str, list[Interval]] | None = None
  # Інтервали нової версії по підчергах
  current: dict[str, list[Interval]] | None = None

  @property
  def queue_codes(self) -> list[str]:
    return list(self.changes)


async def store_schedules(
  session: AsyncSession,
  city_id: int,
  days: Iterable[DaySchedule],
  fetched_at: dt.datetime,
) -> list[ScheduleChanged]:
  """Зберігає нові версії графіків і повертає події змін.

  Не фіксує транзакцію: викликайте всередині session.begin(), щоб версії всіх дат
  записались разом або не записались зовсім.
  """
  queue_ids = {queue.code: queue.id for queue in await cities.list_queues(session, city_id)}
  codes_by_id = {queue_id: code for code, queue_id in queue_ids.items()}
  events: list[ScheduleChanged] = []

  for day in days:
    unknown = set(day.queues) - set(queue_ids)
    if unknown:
      raise UnknownQueueError(
        f'Місто {city_id}: невідомі підчерги {", ".join(sorted(unknown))} у графіку на {day.date}'
      )

    digest = content_hash(day)
    latest = await schedules.get_latest_schedule(session, city_id, day.date)
    if latest is not None and latest.content_hash == digest:
      continue

    previous: dict[str, list[Interval]] | None = None
    if latest is not None:
      previous = {}
      for row in latest.intervals:
        previous.setdefault(codes_by_id[row.queue_id], []).append(
          Interval(row.start_minute, row.end_minute)
        )

    stored = await schedules.add_schedule_version(
      session,
      city_id=city_id,
      date=day.date,
      content_hash=digest,
      source_url=day.source_url,
      raw_text=day.raw_text,
      fetched_at=fetched_at,
      intervals=[
        IntervalRow(queue_ids[code], interval.start_minute, interval.end_minute)
        for code, intervals in sorted(day.queues.items())
        for interval in sorted(intervals)
      ],
    )

    changes = diff_schedules(previous, day.queues)
    logger.info(
      'Нова версія графіка: місто %s, %s, версія %s, змінені підчерги: %s',
      city_id,
      day.date,
      stored.version,
      ', '.join(changes) or '—',
    )
    if latest is None or changes:
      events.append(
        ScheduleChanged(
          city_id=city_id,
          date=day.date,
          schedule_id=stored.id,
          version=stored.version,
          is_new_date=latest is None,
          changes=changes,
          previous=previous,
          current={code: sorted(intervals) for code, intervals in day.queues.items()},
        )
      )
  return events
