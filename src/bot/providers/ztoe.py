"""Житомиробленерго (ztoe.com.ua).

Сторінка https://www.ztoe.com.ua/unhooking-search.php (windows-1251) містить таблиці
«Графіки погодинних відключень»: окрема таблиця на кожну дату (сьогодні, інколи завтра),
у заголовку дата 07.12.2026 і 48 півгодинних стовпців 00:00-00:30 … 23:30-24:00.
Кожен рядок це підчерга (посилання pidcherga_id з кодом «1.1») і 48 клітинок, стан
яких передано лише кольором фону: червоний (#ff3333) відключення, білий (#ffffff) світло є.
Інший колір або інша кількість клітинок дає ParseError.
"""

import datetime as dt
import re
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser, LexborNode

from bot.domain.schedule import DaySchedule, Interval
from bot.providers.base import ParseError, ScheduleProvider
from bot.providers.common import fetch_text, merge_intervals, normalize
from bot.providers.registry import register

URL = 'https://www.ztoe.com.ua/unhooking-search.php'
TIMEZONE = ZoneInfo('Europe/Kyiv')
QUEUE_CODES = frozenset(f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2))
SLOTS = 48

OUTAGE_COLORS = frozenset({'#ff3333'})
LIGHT_COLORS = frozenset({'#ffffff', '#fff', 'white'})

_DATE_RE = re.compile(r'(?<!\d)(\d{2})\.(\d{2})\.(\d{4})(?!\d)')
_BACKGROUND_RE = re.compile(r'background(?:-color)?\s*:\s*([^;]+)', re.IGNORECASE)
_UPDATED_RE = re.compile(r'Дата оновлення інформації\s*-\s*[\d:]+\s+[\d.]+')
_CODE_RE = re.compile(r'^\d+\.\d+$')


def _is_schedule(table: LexborNode) -> bool:
  text = table.text(separator=' ')
  return '00:00-00:30' in text and '23:30-24:00' in text


def _schedule_tables(tree: LexborHTMLParser) -> list[LexborNode]:
  """Найглибші таблиці графіка: сторінка загорнута в таблиці макета, які теж містять текст."""
  tables = []
  for table in tree.css('table'):
    if not _is_schedule(table):
      continue
    if any(_is_schedule(inner) for inner in table.css('table') if inner.mem_id != table.mem_id):
      continue
    if len(set(_DATE_RE.findall(table.text(separator=' ')))) != 1:
      raise ParseError('Таблиця графіка без дати або з кількома датами')
    tables.append(table)
  return tables


def _color(cell: LexborNode) -> str:
  match = _BACKGROUND_RE.search(cell.attributes.get('style') or '')
  return match[1].strip().lower() if match else ''


def _parse_table(table: LexborNode) -> tuple[dt.date, dict[str, list[Interval]]]:
  day, month, year = _DATE_RE.findall(table.text(separator=' '))[0]
  try:
    date = dt.date(int(year), int(month), int(day))
  except ValueError as error:
    raise ParseError(f'Некоректна дата графіка: {day}.{month}.{year}') from error

  queues: dict[str, list[Interval]] = {}
  for row in table.css('tr'):
    label = row.css_first('a[href*="pidcherga_id"] b')
    if label is None:
      continue
    code = label.text().strip()
    if not _CODE_RE.match(code):
      raise ParseError(f'Некоректний код підчерги {code!r} у графіку на {date}')
    cells = [
      cell
      for cell in row.css('td')
      if cell.css_first('a[href*="pidcherga_id"]') is not None and cell.css_first('b') is None
    ]
    if len(cells) != SLOTS:
      raise ParseError(f'Підчерга {code} на {date}: {len(cells)} клітинок замість {SLOTS}')
    intervals = []
    for slot, cell in enumerate(cells):
      color = _color(cell)
      if color in OUTAGE_COLORS:
        intervals.append(Interval(slot * 30, slot * 30 + 30))
      elif color not in LIGHT_COLORS:
        raise ParseError(f'Невідомий колір {color!r} у підчерзі {code} на {date}')
    if code in queues:
      raise ParseError(f'Підчерга {code} повторюється у графіку на {date}')
    queues[code] = merge_intervals(intervals)

  missing = QUEUE_CODES - set(queues)
  if missing:
    raise ParseError(f'Графік на {date} неповний, немає підчерг: {", ".join(sorted(missing))}')
  return date, queues


def parse_page(html: str, url: str) -> list[DaySchedule]:
  tree = LexborHTMLParser(html)
  tables = _schedule_tables(tree)
  if not tables:
    raise ParseError(f'{url}: не знайдено таблиць графіка погодинних відключень')
  updated = _UPDATED_RE.search(normalize(tree.body.text(separator=' ') if tree.body else ''))
  days: dict[dt.date, DaySchedule] = {}
  for table in tables:
    date, queues = _parse_table(table)
    if date in days:
      raise ParseError(f'{url}: дві таблиці на {date}')
    raw = (updated[0] + '\n' if updated else '') + normalize(table.text(separator=' '))
    days[date] = DaySchedule(date, queues, url, raw)
  return [days[date] for date in sorted(days)]


@register
class ZtoeProvider(ScheduleProvider):
  key = 'ztoe'
  queue_lookup_url = URL

  def today(self) -> dt.date:
    return dt.datetime.now(TIMEZONE).date()

  async def fetch(self) -> list[DaySchedule]:
    today = self.today()
    days = [day for day in parse_page(await fetch_text(self.http, URL), URL) if day.date >= today]
    if not any(day.date == today for day in days):
      raise ParseError(f'{URL}: немає графіка на сьогодні ({today})')
    return days
