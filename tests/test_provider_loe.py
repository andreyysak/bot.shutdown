import datetime as dt
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from bot.domain.schedule import Interval
from bot.providers import common, loe, registry
from bot.providers.base import FetchError, ParseError

FIXTURES = Path(__file__).parent / 'fixtures' / 'loe'
TODAY = dt.date(2026, 12, 7)
URL = 'https://api.loe.lviv.ua/api/menu_items/238'


def fixture(name: str) -> dict[str, Any]:
  data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding='utf-8'))
  return data


def item(name: str, raw_html: str = '', image: str | None = None) -> dict[str, Any]:
  return {'name': name, 'rawHtml': raw_html, 'imageUrl': image}


def full_html(date: str, overrides: dict[str, str] | None = None) -> str:
  lines = {f'{g}.{s}': 'Електроенергія є.' for g in range(1, 7) for s in (1, 2)}
  lines.update(overrides or {})
  body = ''.join(f'<p>Група {code}. {text}</p>' for code, text in lines.items())
  return f'<div><p><b>Графік погодинних відключень на {date}</b></p>{body}</div>'


@pytest.fixture(autouse=True)
def reset(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
  monkeypatch.setattr(common, 'RETRY_DELAY_SECONDS', 0)
  ids = dict(loe.LoeProvider.item_ids)
  yield
  loe.LoeProvider.item_ids = ids


# Розбір


def test_today_fixture() -> None:
  day = loe.parse_item(fixture('today_2026-12-07.json'), URL)

  assert day is not None
  assert day.date == TODAY
  assert set(day.queues) == loe.QUEUE_CODES
  assert day.queues['1.1'] == [Interval(720, 960)]
  assert day.queues['1.2'] == [Interval(480, 720), Interval(960, 1080)]
  assert day.queues['3.2'] == [Interval(480, 720), Interval(1020, 1080), Interval(1320, 1440)]
  assert day.queues['5.1'] == [Interval(930, 1170)]
  assert 'Інформація станом на' in day.raw_text


def test_tomorrow_fixture() -> None:
  day = loe.parse_item(fixture('tomorrow_2026-12-08.json'), URL)

  assert day is not None and day.date == dt.date(2026, 12, 8)
  assert day.queues['2.2'] == [Interval(750, 990), Interval(1350, 1440)]


def test_group_with_light_has_no_outages() -> None:
  day = loe.parse_item(fixture('archive_groups_with_light.json'), URL)

  assert day is not None
  assert any(intervals == [] for intervals in day.queues.values())
  assert any(intervals for intervals in day.queues.values())


def test_broken_and_image_only_items_are_errors() -> None:
  # «з 00:00 до 00:00» не означає ні «весь день», ні «немає відключень»
  with pytest.raises(ParseError):
    loe.parse_item(fixture('archive_broken_zero_times.json'), URL)
  with pytest.raises(ParseError, match='картинкою'):
    loe.parse_item(fixture('archive_image_only.json'), URL)


def test_empty_item_is_not_published() -> None:
  assert loe.parse_item(item('Tomorrow'), URL) is None


@pytest.mark.parametrize(
  ('raw_html', 'error'),
  [
    (full_html('07.12.2026', {'1.1': 'Електроенергії немає ввечері.'}), 'розібрати години'),
    (full_html('07.12.2026', {'1.1': 'Світла не буде.'}), 'Невідомий формат'),
    (full_html('07.12.2026').replace('<p>Група 6.2. Електроенергія є.</p>', ''), 'немає груп'),
    (full_html('07.12.2026').replace('на 07.12.2026', 'на сьогодні'), 'Немає дати'),
  ],
)
def test_parse_errors(raw_html: str, error: str) -> None:
  with pytest.raises(ParseError, match=error):
    loe.parse_item(item('Today', raw_html), URL)


# Отримання


def api(routes: dict[str, Any], calls: list[str]) -> Callable[[httpx.Request], httpx.Response]:
  def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path + (f'?{request.url.query.decode()}' if request.url.query else '')
    calls.append(path)
    if path not in routes:
      return httpx.Response(404)
    return httpx.Response(200, json=routes[path])

  return handler


def make_provider(routes: dict[str, Any], calls: list[str]) -> loe.LoeProvider:
  provider = loe.LoeProvider(httpx.AsyncClient(transport=httpx.MockTransport(api(routes, calls))))
  provider.today = lambda: TODAY  # type: ignore[method-assign]
  return provider


def test_provider_is_registered() -> None:
  assert registry.get_provider_class('loe') is loe.LoeProvider


async def test_fetch_reads_only_light_items() -> None:
  calls: list[str] = []
  provider = make_provider(
    {
      '/api/menu_items/238': fixture('today_2026-12-07.json'),
      '/api/menu_items/256': fixture('tomorrow_2026-12-08.json'),
    },
    calls,
  )

  days = await provider.fetch()

  assert [d.date for d in days] == [TODAY, dt.date(2026, 12, 8)]
  assert calls == ['/api/menu_items/238', '/api/menu_items/256']


async def test_fetch_finds_new_ids_in_menu() -> None:
  calls: list[str] = []
  menu = fixture('menus_2026-12-07.json')
  for entry in menu['hydra:member'][0]['menuItems']:
    entry['id'] += 1000
  provider = make_provider(
    {
      '/api/menus?page=1&type=photo-grafic': menu,
      '/api/menu_items/1238': fixture('today_2026-12-07.json'),
      '/api/menu_items/1256': fixture('tomorrow_2026-12-08.json'),
    },
    calls,
  )

  assert len(await provider.fetch()) == 2
  assert loe.LoeProvider.item_ids == {'Today': 1238, 'Tomorrow': 1256}


async def test_tomorrow_not_published_yet_and_stale_today() -> None:
  calls: list[str] = []
  # Після півночі «Tomorrow» уже містить сьогоднішній графік, а «Today» вчорашній
  provider = make_provider(
    {
      '/api/menu_items/238': item('Today', full_html('06.12.2026')),
      '/api/menu_items/256': item('Tomorrow', full_html('07.12.2026')),
    },
    calls,
  )
  assert [d.date for d in await provider.fetch()] == [TODAY]

  provider = make_provider(
    {
      '/api/menu_items/238': item('Today', full_html('07.12.2026')),
      '/api/menu_items/256': item('Tomorrow', '', image='/media/x.png'),
    },
    calls,
  )
  assert [d.date for d in await provider.fetch()] == [TODAY]


async def test_fetch_without_today_is_an_error() -> None:
  provider = make_provider(
    {
      '/api/menu_items/238': item('Today', full_html('06.12.2026')),
      '/api/menu_items/256': item('Tomorrow'),
    },
    [],
  )
  with pytest.raises(ParseError, match='на сьогодні'):
    await provider.fetch()


async def test_html_stub_instead_of_json_is_fetch_error() -> None:
  transport = httpx.MockTransport(lambda request: httpx.Response(200, text='<html>stub</html>'))
  provider = loe.LoeProvider(httpx.AsyncClient(transport=transport))
  with pytest.raises(FetchError):
    await provider.fetch()
