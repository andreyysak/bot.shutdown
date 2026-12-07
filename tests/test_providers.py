import ast
import datetime as dt
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import City, Queue
from bot.db.repositories import cities, schedules
from bot.db.repositories.schedules import IntervalRow
from bot.domain.schedule import DaySchedule, Interval
from bot.providers import registry
from bot.providers.base import AddressLookup, AddressOption, ParseError, ScheduleProvider

SRC = Path(__file__).resolve().parent.parent / 'src' / 'bot'
ALLOWED_PROVIDER_IMPORTS = {'bot.providers', 'bot.providers.base', 'bot.providers.registry'}

DAY = dt.date(2026, 12, 7)


class FakeProvider(ScheduleProvider):
  key = 'fake'
  result: list[DaySchedule] | Exception = []

  async def fetch(self) -> list[DaySchedule]:
    if isinstance(self.result, Exception):
      raise self.result
    return self.result


class FakeLookupProvider(ScheduleProvider):
  key = 'fake_lookup'

  async def fetch(self) -> list[DaySchedule]:
    return []

  async def search_settlements(self, term: str) -> list[AddressOption]:
    return [AddressOption('1', 'Хмельницький')]

  async def search_streets(self, settlement_id: str, term: str) -> list[AddressOption]:
    return []

  async def list_houses(self, street_id: str) -> list[str]:
    return []

  async def find_queues(self, street_id: str, house: str) -> list[str]:
    return ['1.1', '4.2']


@pytest.fixture
def fake_providers() -> Iterator[None]:
  registry.register(FakeProvider)
  registry.register(FakeLookupProvider)
  yield
  registry.unregister(FakeProvider.key)
  registry.unregister(FakeLookupProvider.key)
  FakeProvider.result = []


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
  async with httpx.AsyncClient() as client:
    yield client


def test_unknown_provider() -> None:
  with pytest.raises(registry.UnknownProviderError):
    registry.get_provider_class('no-such-city')


def test_duplicate_key_is_rejected(fake_providers: None) -> None:
  other = type('OtherFake', (FakeProvider,), {})
  with pytest.raises(ValueError, match='вже зареєстровано'):
    registry.register(other)
  registry.register(FakeProvider)  # повторна реєстрація того самого класу допустима


async def test_address_lookup_is_optional(fake_providers: None, http: httpx.AsyncClient) -> None:
  assert not isinstance(registry.create_provider('fake', http), AddressLookup)
  lookup = registry.create_provider('fake_lookup', http)
  assert isinstance(lookup, AddressLookup)
  assert await lookup.find_queues('7', '12') == ['1.1', '4.2']


def test_core_does_not_import_concrete_providers() -> None:
  violations = []
  for path in SRC.rglob('*.py'):
    if (SRC / 'providers') in path.parents:
      continue
    for node in ast.walk(ast.parse(path.read_text())):
      names: list[str] = []
      if isinstance(node, ast.Import):
        names = [alias.name for alias in node.names]
      elif isinstance(node, ast.ImportFrom) and node.module:
        names = [node.module]
        if node.module == 'bot.providers':
          names += [f'bot.providers.{alias.name}' for alias in node.names]
      for name in names:
        if name.startswith('bot.providers') and name not in ALLOWED_PROVIDER_IMPORTS:
          violations.append(f'{path.relative_to(SRC)}: {name}')
  assert violations == []


async def _city_with_fake_provider(session: AsyncSession) -> City:
  city = City(slug='fakeville', name='Фейкове', provider_key='fake', timezone='Europe/Kyiv')
  city.queues = [Queue(code='1.1'), Queue(code='1.2')]
  session.add(city)
  await session.flush()
  return city


async def test_fake_provider_goes_full_path(
  fake_providers: None, http: httpx.AsyncClient, session: AsyncSession
) -> None:
  city = await _city_with_fake_provider(session)
  FakeProvider.result = [
    DaySchedule(
      date=DAY,
      queues={'1.1': [Interval(660, 840), Interval(1020, 1260)], '1.2': []},
      source_url='https://example.com/schedule',
      raw_text='Підчерга 1.1 – 11:00-14:00; 17:00-21:00.',
    )
  ]

  provider = registry.create_provider(city.provider_key, http)
  queue_ids = {q.code: q.id for q in await cities.list_queues(session, city.id)}
  for day in await provider.fetch():
    rows = [
      IntervalRow(queue_ids[code], interval.start_minute, interval.end_minute)
      for code, intervals in day.queues.items()
      for interval in intervals
    ]
    await schedules.add_schedule_version(
      session, city.id, day.date, 'f' * 64, day.source_url, day.raw_text,
      dt.datetime.now(dt.UTC), rows,
    )  # fmt: skip

  stored = await schedules.get_latest_schedule(session, city.id, DAY)
  assert stored is not None
  assert [(i.queue_id, str(Interval(i.start_minute, i.end_minute))) for i in stored.intervals] == [
    (queue_ids['1.1'], '11:00–14:00'),
    (queue_ids['1.1'], '17:00–21:00'),
  ]


async def test_provider_error_is_not_empty_schedule(
  fake_providers: None, http: httpx.AsyncClient
) -> None:
  FakeProvider.result = ParseError('Не знайдено дату графіка')
  with pytest.raises(ParseError):
    await registry.create_provider('fake', http).fetch()
