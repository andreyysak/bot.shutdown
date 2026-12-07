"""Рівнеобленерго (roe.vsei.ua).

На сторінці https://www.roe.vsei.ua/disconnections таблиця «Графік погодинних відключень (ГПВ)»:
рядок «Підчерга | 1.1 | 1.2 | … | 6.2», далі по рядку на дату («07.12.2026») з клітинками,
де через <br> перелічено проміжки «12:00 - 16:00». Кінець доби записують як 23:59.
Під таблицею «Оновлено: 07.12.2026 22:00».

Порожньої клітинки ще не бачили: поки це ParseError, а не «відключень немає».
"""

import datetime as dt
import re
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser, LexborNode

from bot.domain.schedule import DaySchedule, Interval
from bot.providers.base import ParseError, ScheduleProvider
from bot.providers.common import fetch_text, normalize, parse_time_ranges
from bot.providers.registry import register

URL = 'https://www.roe.vsei.ua/disconnections'
TIMEZONE = ZoneInfo('Europe/Kyiv')
QUEUE_CODES = frozenset(f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2))

_DATE_RE = re.compile(r'^(\d{2})\.(\d{2})\.(\d{4})$')
_END_OF_DAY_RE = re.compile(r'23:59')
_UPDATED_RE = re.compile(r'Оновлено:\s*[\d.]+\s+[\d:]+')


def _cells(row: LexborNode) -> list[str]:
  return [normalize(cell.text(separator=' ')) for cell in row.css('td, th')]


def _parse_cell(text: str, code: str, date: dt.date) -> list[Interval]:
  if not text:
    raise ParseError(f'Порожня клітинка підчерги {code} на {date}')
  # «21:00 - 23:59» означає до кінця доби
  return parse_time_ranges(_END_OF_DAY_RE.sub('24:00', text), f'{date} {code}: {text}')


def parse_page(html: str, url: str) -> list[DaySchedule]:
  tree = LexborHTMLParser(html)
  table = next((t for t in tree.css('table') if 'Підчерга' in t.text()), None)
  if table is None:
    raise ParseError(f'{url}: не знайдено таблиці графіка погодинних відключень')

  codes: list[str] | None = None
  rows: list[tuple[dt.date, list[str]]] = []
  for row in table.css('tr'):
    cells = _cells(row)
    if not cells:
      continue
    if cells[0] == 'Підчерга':
      codes = cells[1:]
      continue
    match = _DATE_RE.match(cells[0])
    if match is None:
      continue
    try:
      date = dt.date(int(match[3]), int(match[2]), int(match[1]))
    except ValueError as error:
      raise ParseError(f'{url}: некоректна дата {cells[0]!r}') from error
    rows.append((date, cells[1:]))

  if codes is None:
    raise ParseError(f'{url}: у таблиці немає рядка з підчергами')
  if set(codes) != QUEUE_CODES or len(codes) != len(QUEUE_CODES):
    raise ParseError(f'{url}: неочікувані підчерги {codes}')
  if not rows:
    raise ParseError(f'{url}: у таблиці немає жодної дати')

  updated = _UPDATED_RE.search(normalize(tree.body.text(separator=' ') if tree.body else ''))
  days: dict[dt.date, DaySchedule] = {}
  for date, values in rows:
    if len(values) != len(codes):
      raise ParseError(f'{url}: на {date} {len(values)} клітинок замість {len(codes)}')
    if date in days:
      raise ParseError(f'{url}: дата {date} повторюється')
    queues = {code: _parse_cell(text, code, date) for code, text in zip(codes, values, strict=True)}
    raw = '\n'.join(
      [*([updated[0]] if updated else []), date.strftime('%d.%m.%Y')]
      + [f'{code}: {text}' for code, text in zip(codes, values, strict=True)]
    )
    days[date] = DaySchedule(date, queues, url, raw)
  return [days[date] for date in sorted(days)]


@register
class RoeProvider(ScheduleProvider):
  key = 'roe'

  def today(self) -> dt.date:
    return dt.datetime.now(TIMEZONE).date()

  async def fetch(self) -> list[DaySchedule]:
    today = self.today()
    days = [day for day in parse_page(await fetch_text(self.http, URL), URL) if day.date >= today]
    if not any(day.date == today for day in days):
      raise ParseError(f'{URL}: немає графіка на сьогодні ({today})')
    return days
