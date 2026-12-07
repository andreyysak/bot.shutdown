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


async def get_queue_intervals(
  session: AsyncSession, city_id: int, queue_id: int, date: dt.date
) -> list[Interval] | None:
  """Інтервали підчерги з останньої версії графіка; None, якщо графіка на дату немає."""
  schedule = await schedules.get_latest_schedule(session, city_id, date)
  if schedule is None:
    return None
  return sorted(
    Interval(row.start_minute, row.end_minute)
    for row in schedule.intervals
    if row.queue_id == queue_id
  )


@dataclass(frozen=True, slots=True)
class ScheduleCard:
  """Усе, що потрібно для показу графіка однієї локації на одну дату.

  intervals: None, якщо графіка на дату ще немає; [] означає «відключень не заплановано».
  next_day: графік наступного дня (для відключень через північ) або None, якщо невідомий.
  checked_at: остання успішна перевірка джерела (UTC).
  """

  label: str | None
  city_name: str
  queue_code: str
  timezone: str
  date: dt.date
  intervals: list[Interval] | None
  next_day: list[Interval] | None
  checked_at: dt.datetime | None


async def build_card(
  session: AsyncSession, city: City, queue_id: int, queue_code: str, label: str | None,
  date: dt.date,
) -> ScheduleCard:  # fmt: skip
  return ScheduleCard(
    label=label,
    city_name=city.name,
    queue_code=queue_code,
    timezone=city.timezone,
    date=date,
    intervals=await get_queue_intervals(session, city.id, queue_id, date),
    next_day=await get_queue_intervals(session, city.id, queue_id, date + dt.timedelta(days=1)),
    checked_at=await schedules.get_last_successful_fetch(session, city.id),
  )
