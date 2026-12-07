import asyncio
import datetime as dt
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from bot.db.models import City, FetchLog, FetchStatus, Queue
from bot.db.repositories import schedules
from bot.domain.schedule import DaySchedule, Interval
from bot.providers import registry
from bot.providers.base import FetchError, ParseError, ScheduleProvider
from bot.services.refresh import CityRef, ScheduleRefresher
from bot.services.schedules import ScheduleChanged

DAY = dt.date(2026, 12, 7)
NOW = dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC)

Result = list[DaySchedule] | Exception


def day(hours: tuple[int, int] = (600, 720)) -> DaySchedule:
  return DaySchedule(DAY, {'1.1': [Interval(*hours)], '1.2': []}, 'https://example.com', 'raw')


class ScriptedProvider(ScheduleProvider):
  """Повертає заздалегідь задані результати по черзі; останній повторюється."""

  key = 'test_scripted'
  results: list[Result] = []
  calls = 0
  running = 0
  max_running = 0
  delay = 0.0

  async def fetch(self) -> list[DaySchedule]:
    cls = type(self)
    cls.calls += 1
    cls.running += 1
    cls.max_running = max(cls.max_running, cls.running)
    try:
      await asyncio.sleep(cls.delay)
      result = cls.results.pop(0) if len(cls.results) > 1 else cls.results[0]
    finally:
      cls.running -= 1
    if isinstance(result, Exception):
      raise result
    return result


class BrokenProvider(ScheduleProvider):
  key = 'test_broken'
  calls = 0

  async def fetch(self) -> list[DaySchedule]:
    type(self).calls += 1
    raise RuntimeError('помилка в коді провайдера')


class Notifier:
  def __init__(self) -> None:
    self.messages: list[str] = []

  async def notify(self, text: str) -> None:
    self.messages.append(text)


@pytest.fixture
def providers() -> Iterator[None]:
  registry.register(ScriptedProvider)
  registry.register(BrokenProvider)
  ScriptedProvider.results = [[day()]]
  ScriptedProvider.calls = ScriptedProvider.max_running = 0
  ScriptedProvider.delay = 0.0
  BrokenProvider.calls = 0
  yield
  registry.unregister(ScriptedProvider.key)
  registry.unregister(BrokenProvider.key)


@pytest.fixture
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
  return async_sessionmaker(engine, expire_on_commit=False)


async def _create_city(
  factory: async_sessionmaker[AsyncSession], slug: str, provider_key: str
) -> CityRef:
  async with factory() as session, session.begin():
    city = City(slug=slug, name=slug.title(), provider_key=provider_key)
    city.queues = [Queue(code='1.1'), Queue(code='1.2')]
    session.add(city)
  return CityRef(city.id, city.name, city.provider_key)


@pytest.fixture
async def cities(
  session_factory: async_sessionmaker[AsyncSession], providers: None
) -> AsyncIterator[tuple[CityRef, CityRef]]:
  """Тестові міста комітяться в базу, тому після тесту їх видаляємо (каскадом)."""
  scripted = await _create_city(session_factory, 'test-scripted', ScriptedProvider.key)
  broken = await _create_city(session_factory, 'test-broken', BrokenProvider.key)
  yield scripted, broken
  async with session_factory() as session, session.begin():
    await session.execute(delete(City).where(City.id.in_([scripted.id, broken.id])))


def make_refresher(
  factory: async_sessionmaker[AsyncSession], notifier: Notifier, **options: object
) -> ScheduleRefresher:
  defaults: dict[str, object] = {
    'interval': 300,
    'alert_after_failures': 3,
    'jitter': 0,
    'clock': lambda: NOW,
  }
  return ScheduleRefresher(
    factory,
    httpx.AsyncClient(),
    notifier,
    **(defaults | options),  # type: ignore[arg-type]
  )


async def fetch_statuses(
  factory: async_sessionmaker[AsyncSession], city_id: int
) -> list[FetchStatus]:
  async with factory() as session:
    result = await session.scalars(
      select(FetchLog.status).where(FetchLog.city_id == city_id).order_by(FetchLog.id)
    )
    return list(result)


async def test_success_then_unchanged(
  session_factory: async_sessionmaker[AsyncSession], cities: tuple[CityRef, CityRef]
) -> None:
  city, _ = cities
  handled: list[ScheduleChanged] = []

  async def on_events(session: AsyncSession, events: list[ScheduleChanged]) -> None:
    handled.extend(events)

  refresher = make_refresher(session_factory, Notifier(), on_events=on_events)

  first = await refresher.refresh_city(city)
  second = await refresher.refresh_city(city)

  assert [(e.date, e.is_new_date) for e in first] == [(DAY, True)]
  assert second == []
  assert handled == first
  assert await fetch_statuses(session_factory, city.id) == [
    FetchStatus.OK,
    FetchStatus.UNCHANGED,
  ]
  async with session_factory() as session:
    assert await schedules.get_last_successful_fetch(session, city.id) == NOW


async def test_restart_does_not_repeat_events(
  session_factory: async_sessionmaker[AsyncSession], cities: tuple[CityRef, CityRef]
) -> None:
  city, _ = cities
  assert await make_refresher(session_factory, Notifier()).refresh_city(city)
  # Новий екземпляр, як після рестарту процесу
  assert await make_refresher(session_factory, Notifier()).refresh_city(city) == []


async def test_alert_after_n_failures_once_and_recovery(
  session_factory: async_sessionmaker[AsyncSession], cities: tuple[CityRef, CityRef]
) -> None:
  city, _ = cities
  ScriptedProvider.results = [FetchError('таймаут')] * 4 + [[day()]]
  notifier = Notifier()
  refresher = make_refresher(session_factory, notifier)

  for _ in range(2):
    await refresher.refresh_city(city)
  assert notifier.messages == []

  await refresher.refresh_city(city)
  await refresher.refresh_city(city)
  assert len(notifier.messages) == 1
  assert '3 рази поспіль' in notifier.messages[0]
  assert 'таймаут' in notifier.messages[0]

  await refresher.refresh_city(city)
  assert notifier.messages[1] == '✅ Test-Scripted: графік знову оновлюється.'
  statuses = await fetch_statuses(session_factory, city.id)
  assert statuses == [FetchStatus.ERROR] * 4 + [FetchStatus.OK]


@pytest.mark.parametrize(
  'error', [ParseError('Не знайдено дату графіка'), None], ids=['parse-error', 'empty']
)
async def test_data_error_alerts_immediately_and_keeps_data(
  session_factory: async_sessionmaker[AsyncSession],
  cities: tuple[CityRef, CityRef],
  error: ParseError | None,
) -> None:
  city, _ = cities
  notifier = Notifier()
  refresher = make_refresher(session_factory, notifier)
  await refresher.refresh_city(city)

  ScriptedProvider.results = [error if error is not None else []]
  await refresher.refresh_city(city)
  await refresher.refresh_city(city)

  assert len(notifier.messages) == 1
  assert 'не вдалося розібрати графік' in notifier.messages[0]
  async with session_factory() as session:
    latest = await schedules.get_latest_schedule(session, city.id, DAY)
  assert latest is not None and latest.version == 1


async def test_unknown_queue_is_data_error(
  session_factory: async_sessionmaker[AsyncSession], cities: tuple[CityRef, CityRef]
) -> None:
  city, _ = cities
  ScriptedProvider.results = [[DaySchedule(DAY, {'9.9': []}, 'u', 'raw')]]
  notifier = Notifier()

  assert await make_refresher(session_factory, notifier).refresh_city(city) == []
  assert 'UnknownQueueError' in notifier.messages[0]


def test_backoff_grows_and_is_capped() -> None:
  refresher = ScheduleRefresher(
    None,  # type: ignore[arg-type]
    None,  # type: ignore[arg-type]
    Notifier(),
    interval=300,
    jitter=0,
    retry_base=60,
    retry_max=1800,
  )
  state = refresher._state(1)
  delays = []
  for failures in range(8):
    state.failures = failures
    delays.append(refresher.next_delay(1))
  assert delays == [300, 60, 120, 240, 480, 960, 1800, 1800]


async def test_same_city_is_never_fetched_in_parallel(
  session_factory: async_sessionmaker[AsyncSession], cities: tuple[CityRef, CityRef]
) -> None:
  city, _ = cities
  ScriptedProvider.delay = 0.05
  refresher = make_refresher(session_factory, Notifier())

  await asyncio.gather(*(refresher.refresh_city(city) for _ in range(3)))

  assert ScriptedProvider.calls == 3
  assert ScriptedProvider.max_running == 1


async def test_broken_provider_does_not_stop_others(
  session_factory: async_sessionmaker[AsyncSession], cities: tuple[CityRef, CityRef]
) -> None:
  scripted, broken = cities
  refresher = make_refresher(
    session_factory, Notifier(), interval=0.01, retry_base=0.01, retry_max=0.01
  )
  # run() бере всі активні міста, тож тимчасово вимикаємо засіяний Хмельницький
  async with session_factory() as session, session.begin():
    seeded = await session.scalar(select(City).where(City.slug == 'khmelnytskyi'))
    assert seeded is not None
    seeded.is_active = False

  stop = asyncio.Event()
  try:
    runner = asyncio.create_task(refresher.run(stop))
    async with asyncio.timeout(5):
      while ScriptedProvider.calls < 3 or BrokenProvider.calls < 3:  # noqa: ASYNC110
        await asyncio.sleep(0.01)
    stop.set()
    await runner
  finally:
    async with session_factory() as session, session.begin():
      seeded = await session.scalar(select(City).where(City.slug == 'khmelnytskyi'))
      assert seeded is not None
      seeded.is_active = True

  assert await fetch_statuses(session_factory, scripted.id) != []
  assert set(await fetch_statuses(session_factory, broken.id)) == {FetchStatus.ERROR}
