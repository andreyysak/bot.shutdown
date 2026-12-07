import datetime as dt
from pathlib import Path

import httpx
import pytest

from bot.domain.schedule import Interval
from bot.providers import common, registry, roe
from bot.providers.base import ParseError

FIXTURE = (Path(__file__).parent / 'fixtures' / 'roe' / 'disconnections_2026-12-07.html').read_text(
  encoding='utf-8'
)
TODAY = dt.date(2026, 12, 7)
CODES = [f'{g}.{s}' for g in range(1, 7) for s in (1, 2)]


def table(rows: dict[str, list[str]], codes: list[str] = CODES) -> str:
  header = '<tr><td>Підчерга</td>' + ''.join(f'<td>{c}</td>' for c in codes) + '</tr>'
  body = ''.join(
    f'<tr><td>{date}</td>' + ''.join(f'<td>{cell}</td>' for cell in cells) + '</tr>'
    for date, cells in rows.items()
  )
  return f'<table>{header}{body}</table><p>Оновлено: 07.12.2026 22:00</p>'


def cells(first: str = '12:00 - 16:00') -> list[str]:
  return [first] + ['08:00 - 10:00'] * 11


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(common, 'RETRY_DELAY_SECONDS', 0)


def test_fixture() -> None:
  today, tomorrow = roe.parse_page(FIXTURE, roe.URL)

  assert (today.date, tomorrow.date) == (TODAY, dt.date(2026, 12, 8))
  assert set(today.queues) == roe.QUEUE_CODES
  assert today.queues['2.1'] == [Interval(480, 720), Interval(960, 1200)]
  # «21:00 - 23:59» до кінця доби
  assert today.queues['6.2'] == [Interval(720, 960), Interval(1260, 1440)]
  assert tomorrow.queues['3.1'] == [Interval(360, 540), Interval(1200, 1440)]
  assert today.raw_text.startswith('Оновлено: 07.12.2026 22:00\n07.12.2026\n1.1: 12:00 - 16:00')


def test_several_ranges_in_one_cell() -> None:
  [day] = roe.parse_page(table({'07.12.2026': cells('00:00 - 02:00<br>21:00 - 23:59')}), roe.URL)
  assert day.queues['1.1'] == [Interval(0, 120), Interval(1260, 1440)]


@pytest.mark.parametrize(
  ('html', 'error'),
  [
    (table({'07.12.2026': cells('')}), 'Порожня клітинка'),
    (table({'07.12.2026': cells('за потреби')}), 'розібрати години'),
    (table({'07.12.2026': cells()[:11]}), '11 клітинок'),
    (table({'07.12.2026': cells()}, CODES[:11]), 'неочікувані підчерги'),
    (table({}), 'жодної дати'),
    (table({'07.12.2026': cells(), '07.12.2026 ': cells()}), 'повторюється'),
    ('<p>Графік у PDF</p>', 'не знайдено таблиці'),
  ],
)
def test_parse_errors(html: str, error: str) -> None:
  with pytest.raises(ParseError, match=error):
    roe.parse_page(html, roe.URL)


def make_provider(html: str) -> roe.RoeProvider:
  def handler(request: httpx.Request) -> httpx.Response:
    assert 'shutdown-bot' in request.headers['User-Agent']
    return httpx.Response(200, text=html)

  provider = roe.RoeProvider(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
  provider.today = lambda: TODAY  # type: ignore[method-assign]
  return provider


def test_provider_is_registered() -> None:
  assert registry.get_provider_class('roe') is roe.RoeProvider


async def test_fetch_keeps_today_and_later() -> None:
  html = table({'06.12.2026': cells(), '07.12.2026': cells(), '08.12.2026': cells()})
  assert [d.date for d in await make_provider(html).fetch()] == [TODAY, dt.date(2026, 12, 8)]

  with pytest.raises(ParseError, match='на сьогодні'):
    await make_provider(table({'06.12.2026': cells()})).fetch()
