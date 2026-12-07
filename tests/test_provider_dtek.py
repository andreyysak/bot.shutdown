import datetime as dt
import json
import re
from pathlib import Path

import httpx
import pytest

from bot.domain.schedule import Interval
from bot.providers import common, dtek, registry
from bot.providers.base import FetchError, ParseError

FIXTURES = Path(__file__).parent / 'fixtures' / 'dtek'
URL = 'https://www.dtek-oem.com.ua/ua/shutdowns'
TODAY = dt.date(2026, 12, 7)
MIDNIGHT = 1796594400  # 07.12.2026 00:00 за Києвом


def fixture(name: str) -> str:
  return (FIXTURES / name).read_text(encoding='utf-8')


def page(days: dict[int, dict[str, dict[str, str]]]) -> str:
  fact = {'data': {str(ts): groups for ts, groups in days.items()}, 'update': '07.12.2026 21:21'}
  return f'<script>DisconSchedule.fact = {json.dumps(fact)}\nDisconSchedule.x = 1</script>'


def hours(**overrides: str) -> dict[str, str]:
  values = {str(h): 'yes' for h in range(1, 25)}
  values.update({key.removeprefix('h'): value for key, value in overrides.items()})
  return values


def groups(**special: dict[str, str]) -> dict[str, dict[str, str]]:
  result = {f'GPV{g}.{s}': hours() for g in range(1, 7) for s in (1, 2)}
  result.update({f'GPV{code.replace("_", ".")}': value for code, value in special.items()})
  return result


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(common, 'RETRY_DELAY_SECONDS', 0)


def test_odesa_fixture() -> None:
  today, tomorrow = dtek.parse_page(fixture('oem_2026-12-07.html'), URL)

  assert (today.date, tomorrow.date) == (TODAY, dt.date(2026, 12, 8))
  assert set(today.queues) == dtek.QUEUE_CODES
  # 11–17 і 21–24 години: 10:00–17:00 і 20:00–24:00
  assert today.queues['1.1'] == [Interval(600, 1020), Interval(1200, 1440)]
  # «first» у 14-й і 21-й годинах: без світла лише перші 30 хв
  assert tomorrow.queues['1.1'] == [Interval(480, 810), Interval(1020, 1230)]
  assert '"update": "07.12.2026 21:21"' in today.raw_text


def test_half_hours_and_light_all_day() -> None:
  [day] = dtek.parse_page(
    page({MIDNIGHT: groups(**{'1_1': hours(h1='second', h2='no', h3='first', h24='first')})}), URL
  )

  assert day.queues['1.1'] == [Interval(30, 150), Interval(1380, 1410)]
  assert day.queues['6.2'] == []


@pytest.mark.parametrize(
  ('html', 'error'),
  [
    (page({MIDNIGHT: groups(**{'1_1': hours(h5='maybe')})}), 'невідоме значення'),
    (page({MIDNIGHT: groups(**{'1_1': {'1': 'yes'}})}), 'не 24 години'),
    (page({MIDNIGHT: {'GPV1.1': hours()}}), 'неповний'),
    (page({}), 'жодного дня'),
    ('<html><body>Технічні роботи</body></html>', 'немає DisconSchedule.fact'),
    ('<script>DisconSchedule.fact = {"data": </script>', 'коректним JSON'),
  ],
)
def test_parse_errors(html: str, error: str) -> None:
  with pytest.raises(ParseError, match=error):
    dtek.parse_page(html, URL)


def test_extra_queue_is_kept_for_storage_to_reject() -> None:
  # Нову чергу парсер не відкидає мовчки: store_schedules дасть UnknownQueueError і алерт
  [day] = dtek.parse_page(page({MIDNIGHT: groups(**{'7_1': hours()})}), URL)
  assert '7.1' in day.queues


def test_incapsula_stub_is_fetch_error() -> None:
  with pytest.raises(FetchError, match='Incapsula'):
    dtek.parse_page(fixture('incapsula_stub.html'), URL)


def make_provider(html: str, requests: list[httpx.Request]) -> dtek.DtekOdesaProvider:
  def handler(request: httpx.Request) -> httpx.Response:
    requests.append(request)
    return httpx.Response(200, text=html)

  provider = dtek.DtekOdesaProvider(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
  provider.today = lambda: TODAY  # type: ignore[method-assign]
  return provider


def test_provider_is_registered() -> None:
  assert registry.get_provider_class('dtek_oem') is dtek.DtekOdesaProvider


async def test_fetch_uses_browser_headers() -> None:
  requests: list[httpx.Request] = []
  days = await make_provider(fixture('oem_2026-12-07.html'), requests).fetch()

  assert [d.date for d in days] == [TODAY, dt.date(2026, 12, 8)]
  [request] = requests
  assert str(request.url) == URL
  assert re.match(r'Mozilla/5\.0 \(Macintosh', request.headers['User-Agent'])


async def test_fetch_drops_past_days_and_requires_today() -> None:
  yesterday, today = MIDNIGHT - 86400, MIDNIGHT
  days = await make_provider(page({yesterday: groups(), today: groups()}), []).fetch()
  assert [d.date for d in days] == [TODAY]

  with pytest.raises(ParseError, match='на сьогодні'):
    await make_provider(page({yesterday: groups()}), []).fetch()
