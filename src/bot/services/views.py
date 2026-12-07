"""Читання графіків для показу користувачу. Лише з бази, без звернень до джерела."""

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import City
from bot.db.repositories import schedules
from bot.domain.schedule import Interval


def city_today(city: City, now: dt.datetime | None = None) -> dt.date:
  return (now or dt.datetime.now(dt.UTC)).astimezone(ZoneInfo(city.timezone)).date()


@dataclass(frozen=True, slots=True)
class QueueDay:
  date: dt.date
  # None: графіка на цю дату ще немає; [] означає, що відключень не заплановано
  intervals: list[Interval] | None


async def get_queue_day(
  session: AsyncSession, city_id: int, queue_id: int, date: dt.date
) -> QueueDay:
  schedule = await schedules.get_latest_schedule(session, city_id, date)
  if schedule is None:
    return QueueDay(date, None)
  intervals = [
    Interval(row.start_minute, row.end_minute)
    for row in schedule.intervals
    if row.queue_id == queue_id
  ]
  return QueueDay(date, sorted(intervals))
