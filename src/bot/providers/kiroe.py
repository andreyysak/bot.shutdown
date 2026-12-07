"""Кіровоградобленерго, місто Кропивницький.

Сайт kiroe.com.ua публікує лише обсяги («з 06:00 до 12:00 – 1,5 черги»), а графік за
підчергами йде в офіційний Telegram-канал Кропивницьких міських ЕМ. Читаємо його публічну
вебверсію https://t.me/s/SvitloKropyvnytskyiMisto (останні ~20 повідомлень, від старих до нових):

  08.12.2026 за розпорядженням НЕК "Укренерго" буде діяти наступний графік … (ГПВ):
  На 07.12.2026 … внесено зміни до графіка … станом на 18:38 07.12.2026:
  Черга 1.1: 10-13, 14-16, 18-21, 22-24
  Черга 5.2: 09:30-11, 12-14, 14:30-15

Години без хвилин («10-13») означають цілі години. Для кожної дати беремо найновіше
повідомлення. Повідомлення без такого заголовка (фото, оголошення) пропускаємо.
"""

import datetime as dt
import html as html_lib
import re
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

from bot.domain.schedule import DaySchedule, Interval
from bot.providers.base import ParseError, ScheduleProvider
from bot.providers.common import fetch_text, normalize, parse_time_ranges
from bot.providers.registry import register

CHANNEL = 'SvitloKropyvnytskyiMisto'
URL = f'https://t.me/s/{CHANNEL}'
TIMEZONE = ZoneInfo('Europe/Kyiv')
QUEUE_CODES = frozenset(f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2))

_HEADER_RE = re.compile(
  r'^(?:На\s+)?(\d{2})\.(\d{2})\.(\d{4})\b.*графік\w*\s+погодинних\s+відключень', re.IGNORECASE
)
_LINE_RE = re.compile(r'^(?:Під)?черга\s+(\d\.\d)\s*:\s*(.*)$', re.IGNORECASE)
_BARE_HOUR_RE = re.compile(r'(?<![\d:])(\d{1,2})(?![\d:])')
_BR_RE = re.compile(r'<br\s*/?>', re.IGNORECASE)
_TAG_RE = re.compile(r'<[^>]+>')


def _lines(node_html: str) -> list[str]:
  text = html_lib.unescape(_TAG_RE.sub('', _BR_RE.sub('\n', node_html)))
  return [line for line in (normalize(part) for part in text.split('\n')) if line]


def _parse_ranges(text: str, line: str) -> list[Interval]:
  # «10-13» це «10:00-13:00»; «09:30-11» це «09:30-11:00»
  return parse_time_ranges(_BARE_HOUR_RE.sub(lambda m: f'{int(m[1]):02d}:00', text), line)


def _parse_message(lines: list[str], url: str, today: dt.date) -> DaySchedule | None:
  header = _HEADER_RE.match(lines[0]) if lines else None
  if header is None:
    return None
  try:
    date = dt.date(int(header[3]), int(header[2]), int(header[1]))
  except ValueError as error:
    raise ParseError(f'{url}: некоректна дата в {lines[0]!r}') from error
  if date < today:
    return None

  queues: dict[str, list[Interval]] = {}
  for line in lines[1:]:
    match = _LINE_RE.match(line)
    if match is None:
      raise ParseError(f'{url}: незрозумілий рядок {line!r}')
    code, ranges = match.groups()
    if code not in QUEUE_CODES:
      raise ParseError(f'{url}: невідома підчерга {code}')
    if code in queues:
      raise ParseError(f'{url}: підчерга {code} повторюється')
    if not ranges:
      raise ParseError(f'{url}: для підчерги {code} не вказано годин')
    queues[code] = _parse_ranges(ranges, f'{date} {line}')

  missing = QUEUE_CODES - set(queues)
  if missing:
    raise ParseError(f'{url}: графік неповний, немає підчерг: {", ".join(sorted(missing))}')
  return DaySchedule(date, queues, url, '\n'.join(lines))


def parse_channel(html: str, today: dt.date) -> list[DaySchedule]:
  """Найновіший графік для кожної дати від today з публічної сторінки каналу."""
  days: dict[dt.date, DaySchedule] = {}
  for message in LexborHTMLParser(html).css('div.tgme_widget_message[data-post]'):
    text = message.css_first('div.tgme_widget_message_text')
    if text is None:
      continue
    url = f'https://t.me/{message.attributes.get("data-post")}'
    day = _parse_message(_lines(text.html or ''), url, today)
    if day is not None:
      days[day.date] = day  # пізніші повідомлення йдуть нижче й замінюють ранні
  return [days[date] for date in sorted(days)]


@register
class KiroeProvider(ScheduleProvider):
  key = 'kiroe'

  def today(self) -> dt.date:
    return dt.datetime.now(TIMEZONE).date()

  async def fetch(self) -> list[DaySchedule]:
    today = self.today()
    days = parse_channel(await fetch_text(self.http, URL), today)
    if not any(day.date == today for day in days):
      raise ParseError(f'{URL}: серед останніх повідомлень немає графіка на сьогодні ({today})')
    return days
