import datetime as dt
from pathlib import Path

import httpx
import pytest

from bot.domain.schedule import Interval
from bot.providers import common, kiroe, registry
from bot.providers.base import ParseError

FIXTURE = (Path(__file__).parent / 'fixtures' / 'kiroe' / 'channel_2026-12-07.html').read_text(
  encoding='utf-8'
)
TODAY = dt.date(2026, 12, 7)
HEADER = '<b>07.12.2026</b> за розпорядженням НЕК "Укренерго" буде діяти наступний графік погодинних відключень (ГПВ):'  # noqa: E501
CODES = [f'{g}.{s}' for g in range(1, 7) for s in (1, 2)]


def message(post: int, text: str | None) -> str:
  body = f'<div class="tgme_widget_message_text">{text}</div>' if text is not None else ''
  return f'<div class="tgme_widget_message" data-post="{kiroe.CHANNEL}/{post}">{body}</div>'


def schedule(first: str = 'Черга 1.1: 10-13', header: str = HEADER) -> str:
  rows = [first] + [f'Черга {code}: 08-10' for code in CODES[1:]]
  return '<br>'.join([header, '', *rows])


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(common, 'RETRY_DELAY_SECONDS', 0)


def test_fixture_newest_message_per_date() -> None:
  today, tomorrow = kiroe.parse_channel(FIXTURE, TODAY)

  assert (today.date, tomorrow.date) == (TODAY, dt.date(2026, 12, 8))
  # Останнє оновлення на 07.12 (станом на 19:14), а не ранні версії
  assert today.source_url == 'https://t.me/SvitloKropyvnytskyiMisto/2003'
  assert today.raw_text.startswith('На 07.12.2026 за розпорядженням')
  assert 'станом на 19:14 07.12.2026' in today.raw_text
  assert set(today.queues) == kiroe.QUEUE_CODES
  # «09:30-11, 12-14, 14:30-15, 16-19, 20-22»
  assert today.queues['5.2'] == [
    Interval(570, 660),
    Interval(720, 840),
    Interval(870, 900),
    Interval(960, 1140),
    Interval(1200, 1320),
  ]
  assert today.queues['6.1'][2] == Interval(960, 1110)  # 16-18:30
  assert tomorrow.queues['6.2'][0] == Interval(0, 120)  # 00-02
  assert tomorrow.queues['1.1'][-1] == Interval(1080, 1200)


def test_later_message_replaces_earlier_and_others_are_skipped() -> None:
  html = (
    message(1, schedule('Черга 1.1: 10-13'))
    + message(2, None)
    + message(3, 'Шановні споживачі! Графіки на сайті.')
    + message(4, schedule('Черга 1.1: 22-24'))
  )
  [day] = kiroe.parse_channel(html, TODAY)
  assert day.queues['1.1'] == [Interval(1320, 1440)]
  assert day.source_url.endswith('/4')


def test_broken_message_for_past_date_is_ignored() -> None:
  past = schedule('Черга 1.1: за потреби', HEADER.replace('07.12', '06.12'))
  [day] = kiroe.parse_channel(message(1, past) + message(2, schedule()), TODAY)
  assert day.date == TODAY


@pytest.mark.parametrize(
  ('text', 'error'),
  [
    (schedule('Черга 1.1: за потреби'), 'розібрати'),
    (schedule('Черга 1.1:'), 'не вказано годин'),
    (schedule('Черга 7.1: 10-12'), 'невідома підчерга'),
    (schedule('Черга 1.2: 10-12'), 'повторюється'),
    (schedule('Увага! Можливі зміни'), 'незрозумілий рядок'),
    ('<br>'.join([HEADER, 'Черга 1.1: 10-12']), 'неповний'),
  ],
)
def test_parse_errors(text: str, error: str) -> None:
  with pytest.raises(ParseError, match=error):
    kiroe.parse_channel(message(1, text), TODAY)


def make_provider(html: str) -> kiroe.KiroeProvider:
  def handler(request: httpx.Request) -> httpx.Response:
    assert str(request.url) == kiroe.URL
    assert 'shutdown-bot' in request.headers['User-Agent']
    return httpx.Response(200, text=html)

  provider = kiroe.KiroeProvider(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
  provider.today = lambda: TODAY  # type: ignore[method-assign]
  return provider


def test_provider_is_registered() -> None:
  assert registry.get_provider_class('kiroe') is kiroe.KiroeProvider


async def test_fetch() -> None:
  assert [d.date for d in await make_provider(FIXTURE).fetch()] == [TODAY, dt.date(2026, 12, 8)]

  only_tomorrow = message(1, schedule(header=HEADER.replace('07.12', '08.12')))
  with pytest.raises(ParseError, match='на сьогодні'):
    await make_provider(only_tomorrow).fetch()
