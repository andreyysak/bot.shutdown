import datetime as dt

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import Schedule
from bot.db.repositories import cities, schedules
from bot.domain.schedule import DaySchedule, Interval
from bot.services.schedules import UnknownQueueError, store_schedules

TODAY = dt.date(2026, 12, 7)
TOMORROW = dt.date(2026, 12, 8)
NOW = dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC)
CODES = [f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2)]


def day(date: dt.date = TODAY, changes: dict[str, list[Interval]] | None = None) -> DaySchedule:
  queues = {code: [Interval(600, 720)] for code in CODES} | (changes or {})
  return DaySchedule(date, queues, 'https://hoe.com.ua/page', 'сирий текст')


@pytest.fixture
async def city_id(session: AsyncSession) -> int:
  city = await cities.get_city_by_slug(session, 'khmelnytskyi')
  assert city is not None
  return city.id


async def count_versions(session: AsyncSession, city_id: int) -> int:
  count = await session.scalar(select(func.count()).where(Schedule.city_id == city_id))
  return count or 0


async def test_first_schedule_is_new_date(session: AsyncSession, city_id: int) -> None:
  [event] = await store_schedules(session, city_id, [day()], NOW)

  assert (event.date, event.version, event.is_new_date) == (TODAY, 1, True)
  assert event.queue_codes == CODES
  stored = await schedules.get_latest_schedule(session, city_id, TODAY)
  assert stored is not None
  assert len(stored.intervals) == 12


async def test_repeated_fetch_creates_nothing(session: AsyncSession, city_id: int) -> None:
  await store_schedules(session, city_id, [day()], NOW)
  same_data_other_text = DaySchedule(TODAY, day().queues, 'https://other', 'інший HTML')

  events = await store_schedules(session, city_id, [same_data_other_text], NOW)

  assert events == []
  assert await count_versions(session, city_id) == 1


async def test_change_of_one_queue_gives_event_only_for_it(
  session: AsyncSession, city_id: int
) -> None:
  await store_schedules(session, city_id, [day()], NOW)

  [event] = await store_schedules(
    session, city_id, [day(changes={'3.1': [Interval(600, 780)]})], NOW
  )

  assert (event.version, event.is_new_date, event.queue_codes) == (2, False, ['3.1'])
  assert event.changes['3.1'].shifted == [(Interval(600, 720), Interval(600, 780))]


async def test_return_to_previous_state_is_a_change(session: AsyncSession, city_id: int) -> None:
  a, b = day(), day(changes={'3.1': [Interval(0, 60)]})

  results = [await store_schedules(session, city_id, [s], NOW) for s in (a, b, a)]

  assert [[e.version for e in events] for events in results] == [[1], [2], [3]]
  assert results[2][0].queue_codes == ['3.1']
  latest = await schedules.get_latest_schedule(session, city_id, TODAY)
  assert latest is not None
  assert {(i.start_minute, i.end_minute) for i in latest.intervals} == {(600, 720)}


async def test_new_date_and_unchanged_date_together(session: AsyncSession, city_id: int) -> None:
  await store_schedules(session, city_id, [day()], NOW)

  events = await store_schedules(session, city_id, [day(), day(TOMORROW)], NOW)

  assert [(e.date, e.is_new_date) for e in events] == [(TOMORROW, True)]


async def test_unknown_queue_rolls_back_whole_batch(session: AsyncSession, city_id: int) -> None:
  broken = day(TOMORROW, changes={'7.1': [Interval(0, 60)]})

  with pytest.raises(UnknownQueueError, match='7.1'):
    async with session.begin_nested():
      await store_schedules(session, city_id, [day(), broken], NOW)

  assert await count_versions(session, city_id) == 0
