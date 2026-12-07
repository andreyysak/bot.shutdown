import datetime as dt

import httpx
import pytest

from bot.domain.schedule import Interval
from bot.providers import common
from bot.providers.base import FetchError, ParseError


@pytest.mark.parametrize(
  ('text', 'expected'),
  [
    ('з 12:00 до 16:00', [(720, 960)]),
    ('з 08:00 до 12:00, з 16:00 до 18:00.', [(480, 720), (960, 1080)]),
    ('12:00-16:00; 22:00-24:00.', [(720, 960), (1320, 1440)]),
    ('12:00 – 16:00', [(720, 960)]),
    ('22:00-00:00', [(1320, 1440)]),
    ('08.30-10.00', [(510, 600)]),
    # Суміжні проміжки зливаються
    ('з 12:00 до 16:00, з 16:00 до 18:00', [(720, 1080)]),
  ],
)
def test_parse_time_ranges(text: str, expected: list[tuple[int, int]]) -> None:
  assert common.parse_time_ranges(text) == [Interval(*pair) for pair in expected]


@pytest.mark.parametrize(
  'text', ['', 'з 12:00', '12:00-16:00 і ще 3 години', '25:00-26:00', 'з 00:00 до 00:00']
)
def test_parse_time_ranges_rejects_garbage(text: str) -> None:
  with pytest.raises(ParseError):
    common.parse_time_ranges(text)


def test_guess_year_near_new_year() -> None:
  assert common.guess_year(1, 1, dt.date(2026, 12, 31)) == dt.date(2027, 1, 1)
  assert common.guess_year(31, 12, dt.date(2027, 1, 1)) == dt.date(2026, 12, 31)


async def test_fetch_json_rejects_html_stub(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(common, 'RETRY_DELAY_SECONDS', 0)
  stub = '<html><script src="/_Incapsula_Resource"></script></html>'
  transport = httpx.MockTransport(lambda request: httpx.Response(200, text=stub))
  async with httpx.AsyncClient(transport=transport) as http:
    with pytest.raises(FetchError, match='не JSON'):
      await common.fetch_json(http, 'https://example.test/api')
