import datetime as dt
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from bot.domain.schedule import DaySchedule, Interval
from bot.providers import common, hoe, registry
from bot.providers.base import FetchError, ParseError

FIXTURES = Path(__file__).parent / 'fixtures' / 'hoe'
TODAY = dt.date(2026, 12, 7)
ALL_QUEUES = sorted(hoe.QUEUE_CODES)


def fixture(name: str) -> str:
  return (FIXTURES / name).read_text(encoding='utf-8')


def as_text(schedule: DaySchedule) -> dict[str, str]:
  return {code: '; '.join(str(i) for i in intervals) for code, intervals in schedule.queues.items()}


def page(*blocks: str) -> str:
  return '<html><body><div class="post">' + '<hr />'.join(blocks) + '</div></body></html>'


def full_block(header: str, overrides: dict[str, str] | None = None, dash: str = '–') -> str:
  lines = {code: '10:00-12:00.' for code in ALL_QUEUES} | (overrides or {})
  body = '<br />\n'.join(f'Підчерга {code} {dash} {hours}' for code, hours in lines.items())
  return f'<p>{header}</p><p>Години відсутності електроенергії:</p><p>{body}</p>'


HEADER = 'За розпорядженням НЕК «Укренерго» 07.12.2026 р. на Хмельниччині будуть застосовані ГПВ.'


def parse_one(html: str, today: dt.date = TODAY) -> DaySchedule:
  [schedule] = hoe.parse_page(html, 'https://hoe.com.ua/x', today)
  return schedule


# Реальні сторінки


def test_single_schedule_post() -> None:
  schedule = parse_one(fixture('post_2026-11-30_single.html'), dt.date(2026, 11, 29))

  assert schedule.date == dt.date(2026, 11, 30)
  assert as_text(schedule) == {
    '1.1': '11:00–14:00; 17:00–21:00',
    '1.2': '10:00–14:00; 17:00–21:00',
    '2.1': '11:00–14:00; 17:00–21:00',
    '2.2': '10:00–13:00; 16:00–20:00; 23:00–24:00',
    '3.1': '06:00–08:00; 14:00–17:00; 23:00–24:00',
    '3.2': '06:00–08:00; 13:00–17:00',
    '4.1': '06:00–08:00; 12:00–16:00; 21:00–23:00',
    '4.2': '08:00–10:00; 13:00–17:00; 21:00–23:00',
    '5.1': '08:00–12:00; 18:00–22:00',
    '5.2': '08:00–11:00; 18:00–22:00',
    '6.1': '08:00–10:00; 14:00–18:00; 21:00–24:00',
    '6.2': '08:00–11:00; 14:00–18:00',
  }
  assert schedule.raw_text.startswith('За розпорядженням НЕК')


@pytest.mark.parametrize('name', ['page_2026-12-07_updates.html', 'post_2026-12-07_updates.html'])
def test_latest_update_wins(name: str) -> None:
  schedule = parse_one(fixture(name))

  assert schedule.date == TODAY
  assert list(schedule.queues) == ALL_QUEUES
  text = as_text(schedule)
  assert text['1.1'] == '12:00–16:00; 18:00–22:00'
  assert text['5.1'] == '14:30–20:00; 22:00–24:00'
  # Сирий текст містить усі п'ять блоків, найновіший першим
  assert schedule.raw_text.count('Підчерга 1.1') == 4
  assert schedule.raw_text.index('14:30') < schedule.raw_text.index('07.12.2026')


def test_additional_hours_extend_previous_schedule() -> None:
  schedule = parse_one(fixture('post_2026-12-04_additional_night.html'), dt.date(2026, 12, 3))

  text = as_text(schedule)
  assert text['1.2'] == '01:00–04:00; 13:00–16:00; 20:00–22:00'
  assert text['2.1'] == '00:00–01:00; 04:00–06:00; 12:00–16:00; 20:00–22:00'
  assert text['5.2'] == '00:00–01:00; 06:00–08:00; 12:00–16:00; 19:00–22:00'
  # Підчерги без додаткових годин не змінились
  assert text['1.1'] == '12:00–16:00; 19:00–22:00'


def test_date_without_year() -> None:
  schedule = parse_one(fixture('post_2026-11-12_date_without_year.html'), dt.date(2026, 11, 11))

  assert schedule.date == dt.date(2026, 11, 12)
  assert as_text(schedule)['4.1'] == '07:00–08:30; 16:00–19:00'


def test_find_schedule_posts_for_today_and_later() -> None:
  news = fixture('news_2026-12-07.html')

  assert hoe.find_schedule_posts(news, TODAY) == [
    'https://hoe.com.ua/post/prognoz-gpv-na-7-grudnja.html'
  ]
  assert len(hoe.find_schedule_posts(news, dt.date(2026, 12, 4))) == 4
  assert hoe.find_schedule_posts(news, dt.date(2026, 12, 8)) == []


# Толерантність до форматування


@pytest.mark.parametrize('dash', ['–', '—', '-', '‑'])
def test_any_dash_after_queue_label(dash: str) -> None:
  assert parse_one(page(full_block(HEADER, dash=dash))).queues['1.1'] == [Interval(600, 720)]


def test_spaces_nbsp_and_missing_dot() -> None:
  html = page(
    full_block(
      HEADER.replace(' 07.12', '&nbsp;07.12'),
      {'1.1': '08:00 – 10:00;&nbsp;22:00-24:00', '1.2': '8:30-12:00'},
    )
  )
  text = as_text(parse_one(html))
  assert text['1.1'] == '08:00–10:00; 22:00–24:00'
  assert text['1.2'] == '08:30–12:00'


def test_date_without_year_near_new_year() -> None:
  header = 'Оновлено графік погодинних відключень (ГПВ) на 1&nbsp;січня (оновлено з 10:00).'
  assert parse_one(page(full_block(header)), dt.date(2026, 12, 31)).date == dt.date(2027, 1, 1)


def test_blocks_with_different_dates() -> None:
  tomorrow = full_block(HEADER.replace('07.12.2026', '08.12.2026'), {'1.1': '00:00-02:00'})
  schedules = hoe.parse_page(page(tomorrow, full_block(HEADER)), 'u', TODAY)

  assert [s.date for s in schedules] == [TODAY, dt.date(2026, 12, 8)]
  assert schedules[1].queues['1.1'] == [Interval(0, 120)]


def test_announcement_without_outages() -> None:
  header = (
    '08.12.2026 р. графіки погодинних відключень (ГПВ) на Хмельниччині не застосовуватимуться.'
  )
  schedule = parse_one(page(f'<p>{header}</p>'))

  assert schedule.date == dt.date(2026, 12, 8)
  assert schedule.queues == {code: [] for code in ALL_QUEUES}


def test_informational_blocks_are_ignored() -> None:
  info = '<p><a href="/page/arhiv">Архів графіків погодинних відключень</a></p>'
  assert parse_one(page(full_block(HEADER), info)).date == TODAY


# Зламаний HTML


@pytest.mark.parametrize(
  ('html', 'message'),
  [
    ('<html><body><p>Сторінку переміщено</p></body></html>', 'div.post'),
    (page('<p>Технічні роботи</p>'), 'не знайдено графіка'),
    (page(full_block('Графік погодинних відключень (ГПВ):')), 'дату'),
    (page(full_block(HEADER, {'3.1': '10:00-12:00; 11:00-13:00'})), 'перетинаються'),
    (page(full_block(HEADER, {'3.1': '25:00-26:00'})), 'час'),
    (page(full_block(HEADER, {'3.1': '22:00-24:30'})), 'час'),
    (page(full_block(HEADER, {'3.1': '14:00-12:00'})), 'інтервал'),
    (page(full_block(HEADER, {'3.1': 'за окремим графіком'})), 'години'),
    (page(full_block(HEADER, {'3.1': ''})), 'Немає годин'),
    (page(full_block(HEADER, {'7.1': '10:00-12:00'})), 'Невідома підчерга 7.1'),
    (page(full_block(HEADER).replace('Підчерга 6.2', 'Підчерга 6.1')), 'повторюється'),
    (page(full_block(HEADER).replace('Підчерга 6.2', 'Черга 6.2')), 'неповний'),
    (page(full_block(HEADER).replace('Підчерга 6.2 –', 'Підчерга 6.2:')), 'формат'),
    (
      page(
        '<p>Оновлено ГПВ на 7 грудня.</p><p>Додаткові години відсутності електроенергії:</p>'
        '<p>Підчерга 4.2 – 08:00-10:00.</p>'
      ),
      'без основного',
    ),
    (
      page(f'<p>{HEADER}</p><p><img src="/Content/Uploads/2026/12/schedule.png"></p>'),
      'без рядків підчерг',
    ),
  ],
)
def test_broken_html_raises_parse_error(html: str, message: str) -> None:
  with pytest.raises(ParseError, match=message):
    hoe.parse_page(html, 'u', TODAY)


# Завантаження


Handler = Callable[[httpx.Request], httpx.Response]


def make_provider(handler: Handler, today: dt.date = TODAY) -> hoe.HoeProvider:
  provider = hoe.HoeProvider(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
  provider.today = lambda: today  # type: ignore[method-assign]
  return provider


def site(pages: dict[str, str | int]) -> Handler:
  def handler(request: httpx.Request) -> httpx.Response:
    assert 'shutdown-bot' in request.headers['User-Agent']
    content = pages.get(request.url.path, 404)
    if isinstance(content, int):
      return httpx.Response(content)
    return httpx.Response(200, text=content)

  return handler


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(common, 'RETRY_DELAY_SECONDS', 0)


def test_provider_is_registered() -> None:
  assert registry.get_provider_class('hoe') is hoe.HoeProvider


async def test_fetch_today_and_tomorrow_post() -> None:
  tomorrow = page(full_block(HEADER.replace('07.12.2026', '08.12.2026'), {'1.1': '00:00-02:00'}))
  news = '<a href="/post/prognoz-gpv-na-8-grudnja.html">x</a>' + fixture('news_2026-12-07.html')
  provider = make_provider(
    site(
      {
        '/page/pogodinni-vidkljuchennja': fixture('page_2026-12-07_updates.html'),
        '/post/novini-kompaniji': news,
        '/post/prognoz-gpv-na-7-grudnja.html': fixture('post_2026-12-07_updates.html'),
        '/post/prognoz-gpv-na-8-grudnja.html': tomorrow,
      }
    )
  )

  schedules = await provider.fetch()

  assert [s.date for s in schedules] == [TODAY, dt.date(2026, 12, 8)]
  assert schedules[0].source_url == hoe.SCHEDULE_URL
  assert schedules[1].source_url.endswith('prognoz-gpv-na-8-grudnja.html')
  assert schedules[1].queues['1.1'] == [Interval(0, 120)]


async def test_post_with_more_updates_wins() -> None:
  stale_page = page(full_block(HEADER))
  provider = make_provider(
    site(
      {
        '/page/pogodinni-vidkljuchennja': stale_page,
        '/post/novini-kompaniji': fixture('news_2026-12-07.html'),
        '/post/prognoz-gpv-na-7-grudnja.html': fixture('post_2026-12-07_updates.html'),
      }
    )
  )

  [schedule] = await provider.fetch()
  assert schedule.source_url.endswith('prognoz-gpv-na-7-grudnja.html')
  assert as_text(schedule)['1.1'] == '12:00–16:00; 18:00–22:00'


async def test_news_failure_keeps_main_page() -> None:
  provider = make_provider(
    site(
      {
        '/page/pogodinni-vidkljuchennja': fixture('page_2026-12-07_updates.html'),
        '/post/novini-kompaniji': 503,
      }
    )
  )
  [schedule] = await provider.fetch()
  assert schedule.date == TODAY


async def test_retries_server_errors() -> None:
  calls = 0

  def handler(request: httpx.Request) -> httpx.Response:
    nonlocal calls
    if request.url.path == '/page/pogodinni-vidkljuchennja':
      calls += 1
      if calls < 3:
        return httpx.Response(502)
      return httpx.Response(200, text=fixture('page_2026-12-07_updates.html'))
    raise httpx.ConnectError('немає мережі', request=request)

  [schedule] = await make_provider(handler).fetch()
  assert calls == 3
  assert schedule.date == TODAY


@pytest.mark.parametrize('status', [404, 503])
async def test_main_page_http_error(status: int) -> None:
  provider = make_provider(site({'/page/pogodinni-vidkljuchennja': status}))
  with pytest.raises(FetchError, match=str(status)):
    await provider.fetch()


async def test_network_error() -> None:
  def handler(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout('таймаут', request=request)

  with pytest.raises(FetchError, match='таймаут'):
    await make_provider(handler).fetch()


async def test_image_only_post_is_reported() -> None:
  image_post = page(
    '<p>За розпорядженням НЕК «Укренерго» 08.12.2026 р. будуть застосовані графіки '
    'погодинних відключень (ГПВ).</p><p><img src="/Content/Uploads/gpv.png"></p>'
  )
  provider = make_provider(
    site(
      {
        '/page/pogodinni-vidkljuchennja': fixture('page_2026-12-07_updates.html'),
        '/post/novini-kompaniji': '<a href="/post/prognoz-gpv-na-8-grudnja.html">x</a>',
        '/post/prognoz-gpv-na-8-grudnja.html': image_post,
      }
    )
  )
  with pytest.raises(ParseError, match='без рядків підчерг'):
    await provider.fetch()


def test_tomorrow_post() -> None:
  schedule = parse_one(fixture('post_2026-12-08_tomorrow.html'))

  assert schedule.date == dt.date(2026, 12, 8)
  assert list(schedule.queues) == ALL_QUEUES
  assert as_text(schedule)['2.2'] == '01:00–03:00; 08:00–11:00; 15:00–18:00'
