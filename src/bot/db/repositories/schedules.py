import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from bot.db.models import FetchLog, FetchStatus, Schedule, ScheduleInterval


@dataclass(frozen=True, slots=True)
class IntervalRow:
  queue_id: int
  start_minute: int
  end_minute: int


async def get_latest_schedule(
  session: AsyncSession, city_id: int, date: dt.date
) -> Schedule | None:
  """Остання версія графіка міста на дату разом з інтервалами."""
  return await session.scalar(
    select(Schedule)
    .where(Schedule.city_id == city_id, Schedule.date == date)
    .options(selectinload(Schedule.intervals))
    .order_by(Schedule.version.desc())
    .limit(1)
  )


async def add_schedule_version(
  session: AsyncSession,
  city_id: int,
  date: dt.date,
  content_hash: str,
  source_url: str,
  raw_text: str,
  fetched_at: dt.datetime,
  intervals: Iterable[IntervalRow],
) -> Schedule:
  """Додає нову версію графіка (попередня + 1). Рішення, чи дані змінились, приймає сервіс."""
  last_version = await session.scalar(
    select(func.max(Schedule.version)).where(Schedule.city_id == city_id, Schedule.date == date)
  )
  schedule = Schedule(
    city_id=city_id,
    date=date,
    version=(last_version or 0) + 1,
    content_hash=content_hash,
    source_url=source_url,
    raw_text=raw_text,
    fetched_at=fetched_at,
    intervals=[
      ScheduleInterval(
        queue_id=row.queue_id, start_minute=row.start_minute, end_minute=row.end_minute
      )
      for row in intervals
    ],
  )
  session.add(schedule)
  await session.flush()
  return schedule


async def add_fetch_log(
  session: AsyncSession,
  city_id: int,
  started_at: dt.datetime,
  status: FetchStatus,
  error: str | None = None,
) -> FetchLog:
  entry = FetchLog(city_id=city_id, started_at=started_at, status=status, error=error)
  session.add(entry)
  await session.flush()
  return entry


async def get_last_successful_fetch(session: AsyncSession, city_id: int) -> dt.datetime | None:
  """Час останньої успішної перевірки джерела (з новими даними чи без змін)."""
  return await session.scalar(
    select(func.max(FetchLog.started_at)).where(
      FetchLog.city_id == city_id,
      FetchLog.status.in_([FetchStatus.OK, FetchStatus.UNCHANGED]),
    )
  )


async def delete_fetch_log_before(session: AsyncSession, city_id: int, before: dt.datetime) -> None:
  await session.execute(
    delete(FetchLog).where(FetchLog.city_id == city_id, FetchLog.started_at < before)
  )
