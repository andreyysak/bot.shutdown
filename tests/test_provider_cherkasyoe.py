import datetime as dt
from pathlib import Path

import httpx
import pytest

from bot.domain.schedule import Interval
from bot.providers import cherkasyoe, common, registry
from bot.providers.base import ParseError

FIXTURES = Path(__file__).parent / 'fixtures' / 'cherkasyoe'
TODAY = dt.date(2026, 12, 7)
URL_7 = (
  f'{cherkasyoe.BASE_URL}/media/onovleno-hrafik-pohodynnykh-vidklyuchen-hpv-na-7-hrudnya-3?lang=uk'
)
URL_8 = f'{cherkasyoe.BASE_URL}/media/hrafik-pohodynnykh-vidklyuchen-hpv-na-8-hrudnya?lang=uk'


def fixture(name: str) -> str:
  return (FIXTURES / name).read_text(encoding='utf-8')


def post(title: str, lines: list[str], published: str = '07.12.2026 21:26') -> str:
  body = ''.join(f'<p>{line}</p>' for line in lines)
  return (
    f'<main><div class="post-meta-date">{published}</div><h1>{title}</h1>'
    f'<div class="post-article-body"><p>Години відсутності:</p>{body}</div></main>'
  )


def lines(first: str = '1.1&nbsp;<span>06</span><span>:00 - 08:00</span>') -> list[str]:
  return [first] + [f'{g}.{s} 10:00 - 12:00' for g in range(1, 7) for s in (1, 2)][1:]


TITLE = 'Графік погодинних відключень (ГПВ) на 7 грудня'


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(common, 'RETRY_DELAY_SECONDS', 0)


def test_list_takes_newest_post_per_date() -> None:
  assert cherkasyoe.parse_list(fixture('media_2026-12-07.html'), TODAY) == {
    dt.date(2026, 12, 8): URL_8,
    TODAY: URL_7,
  }


def test_fixture_posts() -> None:
  tomorrow = cherkasyoe.parse_post(fixture('post_8-hrudnya.html'), URL_8)
  today = cherkasyoe.parse_post(fixture('post_onovleno_7-hrudnya-3.html'), URL_7)

  assert (today.date, tomorrow.date) == (TODAY, dt.date(2026, 12, 8))
  assert set(today.queues) == cherkasyoe.QUEUE_CODES
  assert today.queues['5.2'] == [Interval(870, 1140), Interval(1260, 1440)]
  # «3.2 19:00 - 23:00» без нерозривного пробілу
  assert today.queues['3.2'] == [Interval(1140, 1380)]
  assert tomorrow.queues['1.1'] == [
    Interval(360, 480),
    Interval(660, 840),
    Interval(960, 1200),
    Interval(1320, 1440),
  ]
  assert today.raw_text.startswith('Оновлено графік погодинних відключень (ГПВ) на 7 грудня\n')


def test_year_comes_from_publication_date() -> None:
  html = post('Графік погодинних відключень (ГПВ) на 1 січня', lines(), '31.12.2026 20:00')
  assert cherkasyoe.parse_post(html, 'u').date == dt.date(2027, 1, 1)


@pytest.mark.parametrize(
  ('html', 'error'),
  [
    (post(TITLE, lines()[:11]), 'немає підчерг: 6.2'),
    (post(TITLE, []), 'лише картинка'),
    (post(TITLE, lines('1.1 за потреби')), 'розібрати'),
    (post(TITLE, lines('1.1')), 'не вказано годин'),
    (post(TITLE, [*lines(), '1.1 10:00 - 12:00']), 'повторюється'),
    (post(TITLE, [*lines(), '7.1 10:00 - 12:00']), 'невідома підчерга'),
    (post('Графік обмеження потужності', lines()), 'дату графіка'),
    ('<html><body><img src="/grafik.png"></body></html>', 'не знайдено заголовка'),
  ],
)
def test_parse_errors(html: str, error: str) -> None:
  with pytest.raises(ParseError, match=error):
    cherkasyoe.parse_post(html, 'u')


def make_provider(pages: dict[str, str]) -> cherkasyoe.CherkasyoeProvider:
  def handler(request: httpx.Request) -> httpx.Response:
    assert 'shutdown-bot' in request.headers['User-Agent']
    return httpx.Response(200, text=pages[str(request.url)])

  provider = cherkasyoe.CherkasyoeProvider(
    httpx.AsyncClient(transport=httpx.MockTransport(handler))
  )
  provider.today = lambda: TODAY  # type: ignore[method-assign]
  return provider


def test_provider_is_registered() -> None:
  assert registry.get_provider_class('cherkasyoe') is cherkasyoe.CherkasyoeProvider


async def test_fetch_today_and_tomorrow() -> None:
  provider = make_provider(
    {
      cherkasyoe.LIST_URL: fixture('media_2026-12-07.html'),
      URL_7: fixture('post_onovleno_7-hrudnya-3.html'),
      URL_8: fixture('post_8-hrudnya.html'),
    }
  )
  assert [d.date for d in await provider.fetch()] == [TODAY, dt.date(2026, 12, 8)]


async def test_broken_tomorrow_is_skipped_but_today_is_required() -> None:
  pages = {
    cherkasyoe.LIST_URL: fixture('media_2026-12-07.html'),
    URL_7: fixture('post_onovleno_7-hrudnya-3.html'),
    URL_8: post('Графік погодинних відключень (ГПВ) на 8 грудня', []),
  }
  assert [d.date for d in await make_provider(pages).fetch()] == [TODAY]

  pages[URL_7] = post(TITLE, [])
  with pytest.raises(ParseError, match='лише картинка'):
    await make_provider(pages).fetch()


async def test_fetch_requires_post_for_today() -> None:
  listing = f'<a href="/media/x">{TITLE.replace("7 грудня", "6 грудня")}</a>'
  with pytest.raises(ParseError, match='на сьогодні'):
    await make_provider({cherkasyoe.LIST_URL: listing}).fetch()
