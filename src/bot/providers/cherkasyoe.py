"""Черкасиобленерго (cherkasyoblenergo.com).

Графіки публікують новинами в https://www.cherkasyoblenergo.com/media?lang=uk, найновіші
першими: «Графік погодинних відключень (ГПВ) на 8 грудня», після змін «Оновлено графік …
на 7 грудня». У пості дата публікації «07.12.2026 21:26» (з неї беремо рік), а в
div.post-article-body по абзацу на підчергу: «1.1 06:00 - 08:00, 11:00 - 14:00».
Цифри в абзаці розірвані між <span>, тому текст склеюємо без роздільника.
"""

import datetime as dt
import logging
import re
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

from bot.domain.schedule import DaySchedule
from bot.providers.base import ParseError, ScheduleProvider
from bot.providers.common import MONTHS, fetch_text, guess_year, normalize, parse_time_ranges
from bot.providers.registry import register

logger = logging.getLogger(__name__)

BASE_URL = 'https://www.cherkasyoblenergo.com'
LIST_URL = f'{BASE_URL}/media?lang=uk'
TIMEZONE = ZoneInfo('Europe/Kyiv')
QUEUE_CODES = frozenset(f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2))

_TITLE_RE = re.compile(
  r'графік погодинних відключень \(ГПВ\) на (\d{1,2}) ([а-яіїєґ]+)', re.IGNORECASE
)
_PUBLISHED_RE = re.compile(r'(\d{2})\.(\d{2})\.(\d{4})')
_LINE_RE = re.compile(r'^(\d\.\d)\s*(.*)$')


def _title_day(title: str) -> tuple[int, int] | None:
  """(день, місяць) із заголовка графіка або None, якщо це інша новина."""
  match = _TITLE_RE.search(normalize(title))
  if match is None:
    return None
  month = MONTHS.get(match[2].lower())
  if month is None:
    raise ParseError(f'Невідомий місяць у заголовку {title!r}')
  return int(match[1]), month


def parse_list(html: str, today: dt.date) -> dict[dt.date, str]:
  """Найновіший пост графіка для кожної дати (список іде від нових до старих)."""
  posts: dict[dt.date, str] = {}
  for link in LexborHTMLParser(html).css('a[href^="/media/"]'):
    day = _title_day(link.text())
    if day is None:
      continue
    date = guess_year(*day, today)
    posts.setdefault(date, BASE_URL + (link.attributes.get('href') or ''))
  return posts


def parse_post(html: str, url: str) -> DaySchedule:
  tree = LexborHTMLParser(html)
  heading = tree.css_first('h1')
  published = tree.css_first('.post-meta-date')
  body = tree.css_first('.post-article-body')
  if heading is None or published is None or body is None:
    raise ParseError(f'{url}: не знайдено заголовка, дати або тексту посту')
  title = normalize(heading.text())
  day = _title_day(title)
  published_match = _PUBLISHED_RE.search(published.text())
  if day is None or published_match is None:
    raise ParseError(f'{url}: не вдалося визначити дату графіка з {title!r}')
  day_of_month, month, year = (int(part) for part in published_match.groups())
  date = guess_year(*day, dt.date(year, month, day_of_month))

  queues = {}
  lines = [title, normalize(published.text())]
  for paragraph in body.css('p'):
    text = normalize(paragraph.text(separator=''))
    match = _LINE_RE.match(text)
    if match is None:
      continue
    code, ranges = match.groups()
    if code not in QUEUE_CODES:
      raise ParseError(f'{url}: невідома підчерга {code}')
    if code in queues:
      raise ParseError(f'{url}: підчерга {code} повторюється')
    if not ranges:
      raise ParseError(f'{url}: для підчерги {code} не вказано годин')
    queues[code] = parse_time_ranges(ranges, f'{date} {text}')
    lines.append(text)

  if not queues:
    raise ParseError(f'{url}: у пості немає графіка текстом (можливо, лише картинка)')
  missing = QUEUE_CODES - set(queues)
  if missing:
    raise ParseError(f'{url}: графік неповний, немає підчерг: {", ".join(sorted(missing))}')
  return DaySchedule(date, queues, url, '\n'.join(lines))


@register
class CherkasyoeProvider(ScheduleProvider):
  key = 'cherkasyoe'

  def today(self) -> dt.date:
    return dt.datetime.now(TIMEZONE).date()

  async def fetch(self) -> list[DaySchedule]:
    today = self.today()
    posts = parse_list(await fetch_text(self.http, LIST_URL), today)
    if today not in posts:
      raise ParseError(f'{LIST_URL}: немає посту з графіком на сьогодні ({today})')

    days = []
    for date in sorted(d for d in posts if d >= today):
      url = posts[date]
      try:
        day = parse_post(await fetch_text(self.http, url), url)
      except ParseError:
        if date == today:
          raise
        logger.warning('Графік Черкас на %s поки не розібрати', date, exc_info=True)
        continue
      if day.date != date:
        raise ParseError(f'{url}: у списку дата {date}, а в пості {day.date}')
      days.append(day)
    return days
