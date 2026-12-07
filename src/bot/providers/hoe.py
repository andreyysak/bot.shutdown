"""Хмельницькобленерго (hoe.com.ua).

Графік публікується серверним HTML у div.post. Сторінка складається з блоків, розділених
<hr>, новіші зверху:

* повний графік: «… 07.12.2026 р. на Хмельниччині будуть застосовані графіки …» або
  «… оновлено графік … на 7 грудня (оновлено з 10:00)», далі рядки
  «Підчерга 1.1 – 12:00-16:00; 22:00-24:00.» для всіх підчерг;
* доповнення: «Додаткові години відсутності електроенергії:» і рядки лише для деяких
  підчерг. Ці години додаються до попереднього графіка тієї ж дати.

Головна сторінка показує графік на сьогодні. Графік на завтра виходить окремим постом
з непередбачуваним slug, тому його шукаємо у стрічці новин компанії.
"""

import asyncio
import datetime as dt
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

import httpx
from selectolax.lexbor import LexborHTMLParser

from bot.domain.schedule import MINUTES_IN_DAY, DaySchedule, Interval
from bot.providers.base import FetchError, ParseError, ScheduleProvider
from bot.providers.registry import register

logger = logging.getLogger(__name__)

BASE_URL = 'https://hoe.com.ua'
SCHEDULE_URL = f'{BASE_URL}/page/pogodinni-vidkljuchennja'
NEWS_URL = f'{BASE_URL}/post/novini-kompaniji'
TIMEZONE = ZoneInfo('Europe/Kyiv')

QUEUE_CODES = frozenset(f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2))

USER_AGENT = 'Mozilla/5.0 (compatible; shutdown-bot/0.1; power outage schedule notifier)'
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
ATTEMPTS = 3
RETRY_DELAY_SECONDS = 2.0
MAX_POSTS = 4

MONTHS = {
  'січня': 1,
  'лютого': 2,
  'березня': 3,
  'квітня': 4,
  'травня': 5,
  'червня': 6,
  'липня': 7,
  'серпня': 8,
  'вересня': 9,
  'жовтня': 10,
  'листопада': 11,
  'грудня': 12,
}
# Транслітерація місяців у slug постів: prognoz-gpv-na-7-grudnja
MONTH_SLUGS = {
  'sichnja': 1,
  'ljutogo': 2,
  'bereznja': 3,
  'kvitnja': 4,
  'travnja': 5,
  'chervnja': 6,
  'lipnja': 7,
  'serpnja': 8,
  'veresnja': 9,
  'zhovtnja': 10,
  'listopada': 11,
  'grudnja': 12,
}

DASHES = '‐‑‒–—―−'
_DASH_RE = re.compile(f'[{DASHES}]')
_SPACE_RE = re.compile(r'[ \t   ]+')

_NUMERIC_DATE_RE = re.compile(r'\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b')
_TEXT_DATE_RE = re.compile(r'\b(\d{1,2})\s+(' + '|'.join(MONTHS) + r')\b', re.IGNORECASE)
_QUEUE_LINE_RE = re.compile(r'^Підчерга\s+(\d+\.\d+)\s*-\s*(.*)$', re.IGNORECASE)
_RANGE_RE = re.compile(r'^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$')
_POST_SLUG_RE = re.compile(r'/post/[\w-]*?-na-(\d{1,2})-([a-z]+)[\w-]*\.html$')
_SCHEDULE_HEADER_RE = re.compile(r'погодинних\s+відключень|\bГПВ\b', re.IGNORECASE)
_ADDITIONAL_RE = re.compile(r'додаткові\s+години', re.IGNORECASE)
_NO_OUTAGES_RE = re.compile(
  r'не\s+(?:будуть\s+|буде\s+)?застосов|не\s+застосовуватим|скасова', re.IGNORECASE
)


@dataclass
class _Block:
  date: dt.date
  additional: bool
  queues: dict[str, list[Interval]]
  text: str


@dataclass
class _DayState:
  queues: dict[str, list[Interval]]
  texts: list[str] = field(default_factory=list)
  blocks: int = 0


def _normalize(text: str) -> str:
  return _SPACE_RE.sub(' ', _DASH_RE.sub('-', text)).strip()


def _to_minute(hours: str, minutes: str, line: str) -> int:
  h, m = int(hours), int(minutes)
  if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m != 0):
    raise ParseError(f'Некоректний час у рядку: {line!r}')
  return h * 60 + m


def _parse_ranges(ranges: str, line: str) -> list[Interval]:
  ranges = ranges.strip().rstrip('.').strip()
  if not ranges:
    raise ParseError(f'Немає годин у рядку: {line!r}')
  intervals = []
  for part in ranges.split(';'):
    match = _RANGE_RE.match(part.strip())
    if match is None:
      raise ParseError(f'Не вдалося розібрати години у рядку: {line!r}')
    start = _to_minute(match[1], match[2], line)
    end = _to_minute(match[3], match[4], line)
    if not 0 <= start < end <= MINUTES_IN_DAY:
      raise ParseError(f'Некоректний інтервал у рядку: {line!r}')
    intervals.append(Interval(start, end))

  intervals.sort()
  for previous, current in zip(intervals, intervals[1:], strict=False):
    if current.start_minute < previous.end_minute:
      raise ParseError(f'Інтервали перетинаються у рядку: {line!r}')
  return intervals


def _guess_year(day: int, month: int, today: dt.date) -> dt.date:
  """Дата без року: беремо найближчу до сьогодні (на межі грудня й січня)."""
  candidates = []
  for year in (today.year - 1, today.year, today.year + 1):
    try:
      candidates.append(dt.date(year, month, day))
    except ValueError:
      continue
  if not candidates:
    raise ParseError(f'Некоректна дата: {day}.{month}')
  return min(candidates, key=lambda candidate: abs((candidate - today).days))


def _find_date(text: str, today: dt.date) -> dt.date | None:
  numeric = _NUMERIC_DATE_RE.search(text)
  if numeric is not None:
    try:
      return dt.date(int(numeric[3]), int(numeric[2]), int(numeric[1]))
    except ValueError as error:
      raise ParseError(f'Некоректна дата: {numeric[0]}') from error
  textual = _TEXT_DATE_RE.search(text)
  if textual is not None:
    return _guess_year(int(textual[1]), MONTHS[textual[2].lower()], today)
  return None


def _block_lines(fragment_html: str) -> list[str]:
  # <br> і межі абзаців стають переносами рядків
  html = re.sub(r'<br\s*/?>', '\n', fragment_html, flags=re.IGNORECASE)
  html = re.sub(r'</(p|div|li|h\d)>', '\n', html, flags=re.IGNORECASE)
  text = LexborHTMLParser(f'<div>{html}</div>').text(separator='')
  return [line for line in (_normalize(raw) for raw in text.splitlines()) if line]


def _parse_block(lines: list[str], today: dt.date) -> _Block | None:
  text = '\n'.join(lines)
  queue_lines = [line for line in lines if line.lower().startswith('підчерга')]
  header = '\n'.join(line for line in lines if not line.lower().startswith('підчерга'))
  date = _find_date(header, today)

  if not queue_lines:
    if date is None or not _SCHEDULE_HEADER_RE.search(header):
      return None  # інформаційний блок, не графік
    if _NO_OUTAGES_RE.search(header):
      return _Block(date, False, {code: [] for code in QUEUE_CODES}, text)
    raise ParseError(f'Блок графіка на {date} без рядків підчерг')

  if date is None:
    raise ParseError('Не знайдено дату графіка')

  queues: dict[str, list[Interval]] = {}
  for line in queue_lines:
    match = _QUEUE_LINE_RE.match(line)
    if match is None:
      raise ParseError(f'Невідомий формат рядка: {line!r}')
    code = match[1]
    if code not in QUEUE_CODES:
      raise ParseError(f'Невідома підчерга {code}')
    if code in queues:
      raise ParseError(f'Підчерга {code} повторюється')
    queues[code] = _parse_ranges(match[2], line)

  additional = bool(_ADDITIONAL_RE.search(header))
  if not additional and set(queues) != QUEUE_CODES:
    missing = ', '.join(sorted(QUEUE_CODES - set(queues)))
    raise ParseError(f'Графік на {date} неповний, немає підчерг: {missing}')
  return _Block(date, additional, queues, text)


def _merge(base: list[Interval], extra: list[Interval]) -> list[Interval]:
  """Об'єднує інтервали, зливаючи ті, що перетинаються або стикаються."""
  merged: list[Interval] = []
  for interval in sorted([*base, *extra]):
    if merged and interval.start_minute <= merged[-1].end_minute:
      last = merged[-1]
      merged[-1] = Interval(last.start_minute, max(last.end_minute, interval.end_minute))
    else:
      merged.append(interval)
  return merged


def _parse(html: str, source_url: str, today: dt.date) -> list[tuple[DaySchedule, int]]:
  """Графіки сторінки разом з кількістю блоків (оновлень) для кожної дати."""
  post = LexborHTMLParser(html).css_first('div.post')
  if post is None:
    raise ParseError('Не знайдено блок div.post')

  fragments = re.split(r'<hr\s*/?>', post.html or '', flags=re.IGNORECASE)
  blocks = [block for block in (_parse_block(_block_lines(f), today) for f in fragments) if block]
  if not blocks:
    raise ParseError('На сторінці не знайдено графіка')

  # Блоки на сторінці йдуть від нових до старих, застосовуємо їх у хронологічному порядку
  days: dict[dt.date, _DayState] = {}
  for block in reversed(blocks):
    state = days.get(block.date)
    if block.additional:
      if state is None:
        raise ParseError(f'Додаткові години на {block.date} без основного графіка')
      for code, intervals in block.queues.items():
        state.queues[code] = _merge(state.queues[code], intervals)
    else:
      state = days[block.date] = _DayState(
        queues=dict(block.queues),
        texts=state.texts if state else [],
        blocks=state.blocks if state else 0,
      )
    state.texts.insert(0, block.text)
    state.blocks += 1

  return [
    (
      DaySchedule(
        date=date,
        queues=dict(sorted(state.queues.items())),
        source_url=source_url,
        raw_text='\n\n'.join(state.texts),
      ),
      state.blocks,
    )
    for date, state in sorted(days.items())
  ]


def parse_page(html: str, source_url: str, today: dt.date) -> list[DaySchedule]:
  """Розбирає головну сторінку або пост з графіком."""
  return [schedule for schedule, _ in _parse(html, source_url, today)]


def find_schedule_posts(html: str, today: dt.date) -> list[str]:
  """Посилання на пости з графіками на сьогодні й пізніші дати зі стрічки новин."""
  tree = LexborHTMLParser(html)
  urls: list[str] = []
  for link in tree.css('a[href]'):
    href = link.attributes.get('href') or ''
    match = _POST_SLUG_RE.search(href)
    if match is None or match[2] not in MONTH_SLUGS:
      continue
    try:
      date = _guess_year(int(match[1]), MONTH_SLUGS[match[2]], today)
    except ParseError:
      continue
    url = httpx.URL(BASE_URL).join(href)
    url = url.copy_with(host='hoe.com.ua')
    if date >= today and str(url) not in urls:
      urls.append(str(url))
  return urls[:MAX_POSTS]


def _pick_freshest(parsed: Iterable[tuple[DaySchedule, int]]) -> list[DaySchedule]:
  """Для кожної дати беремо джерело з найбільшою кількістю оновлень."""
  best: dict[dt.date, tuple[DaySchedule, int]] = {}
  for schedule, blocks in parsed:
    current = best.get(schedule.date)
    if current is None or blocks > current[1]:
      best[schedule.date] = (schedule, blocks)
  return [best[date][0] for date in sorted(best)]


@register
class HoeProvider(ScheduleProvider):
  key = 'hoe'
  queue_lookup_url = f'{BASE_URL}/shutdown/queue'

  def today(self) -> dt.date:
    return dt.datetime.now(TIMEZONE).date()

  async def fetch(self) -> list[DaySchedule]:
    today = self.today()
    parsed = _parse(await self._get(SCHEDULE_URL), SCHEDULE_URL, today)

    # Стрічка новин потрібна лише для графіка на завтра: її збій не скасовує головну сторінку
    try:
      post_urls = find_schedule_posts(await self._get(NEWS_URL), today)
    except FetchError as error:
      logger.warning('Не вдалося отримати стрічку новин hoe.com.ua: %s', error)
      post_urls = []

    for url in post_urls:
      parsed += _parse(await self._get(url), url, today)
    return _pick_freshest(parsed)

  async def _get(self, url: str) -> str:
    last_error: Exception | None = None
    for attempt in range(1, ATTEMPTS + 1):
      try:
        response = await self.http.get(
          url, headers={'User-Agent': USER_AGENT}, timeout=TIMEOUT, follow_redirects=True
        )
        if response.status_code < 500:
          response.raise_for_status()
          return response.text
        last_error = FetchError(f'HTTP {response.status_code} для {url}')
      except httpx.HTTPStatusError as error:
        raise FetchError(f'HTTP {error.response.status_code} для {url}') from error
      except httpx.TransportError as error:
        last_error = error
      if attempt < ATTEMPTS:
        await asyncio.sleep(RETRY_DELAY_SECONDS * attempt)
    raise FetchError(f'Не вдалося завантажити {url}: {last_error}') from last_error
