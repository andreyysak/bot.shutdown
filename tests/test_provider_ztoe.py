import datetime as dt
from pathlib import Path

import httpx
import pytest

from bot.domain.schedule import Interval
from bot.providers import common, registry, ztoe
from bot.providers.base import ParseError

FIXTURE = (Path(__file__).parent / 'fixtures' / 'ztoe' / 'unhooking_2026-12-07.html').read_text(
  encoding='utf-8'
)
TODAY = dt.date(2026, 12, 7)
HEADER = ''.join(f'<td>{h:02d}:{m:02d}-{(h * 60 + m + 30) // 60:02d}:{(m + 30) % 60:02d}</td>'
                 for h in range(24) for m in (0, 30))  # fmt: skip


def table(date: str, colors: dict[str, list[str]]) -> str:
  rows = ''.join(
    f'<tr><td><a href="/unhooking-search.php?pidcherga_id=1"><b>{code}</b></a></td>'
    + ''.join(
      f'<td style="background: {c}"><a href="/unhooking-search.php?pidcherga_id=1">&nbsp;</a></td>'
      for c in cells
    )
    + '</tr>'
    for code, cells in colors.items()
  )
  return f'<table><tr><td>Черга</td><td>{date}</td>{HEADER}</tr>{rows}</table>'


def white(**overrides: list[str]) -> dict[str, list[str]]:
  colors = {f'{g}.{s}': ['#ffffff'] * 48 for g in range(1, 7) for s in (1, 2)}
  colors.update({code.replace('_', '.'): value for code, value in overrides.items()})
  return colors


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(common, 'RETRY_DELAY_SECONDS', 0)


def test_fixture_today_and_tomorrow() -> None:
  today, tomorrow = ztoe.parse_page(FIXTURE, ztoe.URL)

  assert (today.date, tomorrow.date) == (TODAY, dt.date(2026, 12, 8))
  assert set(today.queues) == ztoe.QUEUE_CODES
  assert today.queues['1.1'] == [Interval(360, 480), Interval(720, 960), Interval(1200, 1440)]
  # Півгодинна межа: 14:30–20:00
  assert today.queues['6.2'] == [Interval(480, 720), Interval(870, 1200)]
  assert tomorrow.queues['1.1'][0] == Interval(150, 360)
  assert today.raw_text.startswith('Дата оновлення інформації - 22:00 07.12.2026')


def test_layout_wrapper_table_is_ignored() -> None:
  wrapped = f'<table><tr><td>Меню</td><td>{table("07.12.2026", white())}</td></tr></table>'
  [day] = ztoe.parse_page(wrapped, ztoe.URL)
  assert day.date == TODAY and day.queues['1.1'] == []


def test_red_half_hours_and_light_all_day() -> None:
  red = ['#ffffff'] * 48
  red[0] = red[1] = red[47] = '#FF3333'
  [day] = ztoe.parse_page(table('07.12.2026', white(**{'1_1': red})), ztoe.URL)

  assert day.queues['1.1'] == [Interval(0, 60), Interval(1410, 1440)]
  assert day.queues['6.2'] == []


@pytest.mark.parametrize(
  ('html', 'error'),
  [
    (table('07.12.2026', white(**{'1_1': ['#ffffff'] * 47 + ['#cccccc']})), 'Невідомий колір'),
    (table('07.12.2026', white(**{'1_1': ['#ffffff'] * 47})), '47 клітинок'),
    (table('07.12.2026', {'1.1': ['#ffffff'] * 48}), 'неповний'),
    (table('07.12.2026', white()) + table('07.12.2026', white()), 'дві таблиці'),
    ('<html><body><img src="/grafik.png"></body></html>', 'не знайдено таблиць'),
  ],
)
def test_parse_errors(html: str, error: str) -> None:
  with pytest.raises(ParseError, match=error):
    ztoe.parse_page(html, ztoe.URL)


def make_provider(html: str) -> ztoe.ZtoeProvider:
  def handler(request: httpx.Request) -> httpx.Response:
    assert 'shutdown-bot' in request.headers['User-Agent']
    return httpx.Response(
      200, content=html.encode('cp1251'), headers={'Content-Type': 'text/html; charset=cp1251'}
    )

  provider = ztoe.ZtoeProvider(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
  provider.today = lambda: TODAY  # type: ignore[method-assign]
  return provider


def test_provider_is_registered() -> None:
  assert registry.get_provider_class('ztoe') is ztoe.ZtoeProvider


async def test_fetch_decodes_cp1251() -> None:
  days = await make_provider(FIXTURE).fetch()

  assert [d.date for d in days] == [TODAY, dt.date(2026, 12, 8)]
  assert days[0].raw_text.startswith('Дата оновлення')


async def test_fetch_requires_today() -> None:
  with pytest.raises(ParseError, match='на сьогодні'):
    await make_provider(table('06.12.2026', white())).fetch()
