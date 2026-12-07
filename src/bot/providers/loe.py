"""Львівобленерго (poweron.loe.lviv.ua, API api.loe.lviv.ua).

Сайт бере графік з API Platform: меню /api/menus?type=photo-grafic містить пункти
«Today», «Tomorrow» і «Arhiv». Повне меню важить кілька мегабайтів через архів, тому
читаємо лише пункти /api/menu_items/<id>; id шукаємо в меню, якщо відомі перестали працювати.

У полі rawHtml пункту текст:

  Графік погодинних відключень на 07.12.2026
  Інформація станом на 18:40 07.12.2026
  Група 1.1. Електроенергії немає з 12:00 до 16:00, з 16:00 до 18:00.
  Група 1.2. Електроенергія є.

Групи 1.1–6.2 завжди перелічені всі. Старі графіки бували лише картинкою (imageUrl без тексту).
"""

import datetime as dt
import logging
import re
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

from bot.domain.schedule import DaySchedule, Interval
from bot.providers.base import FetchError, ParseError, ScheduleProvider
from bot.providers.common import fetch_json, normalize, parse_time_ranges
from bot.providers.registry import register

logger = logging.getLogger(__name__)

API_URL = 'https://api.loe.lviv.ua'
MENU_URL = f'{API_URL}/api/menus?page=1&type=photo-grafic'
SITE_URL = 'https://poweron.loe.lviv.ua/'
TIMEZONE = ZoneInfo('Europe/Kyiv')

QUEUE_CODES = frozenset(f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2))

_DATE_RE = re.compile(r'графік\s+погодинних\s+відключень\s+на\s+(\d{2})\.(\d{2})\.(\d{4})', re.I)
_GROUP_RE = re.compile(r'^Група\s+(\d+\.\d+)\.?\s*(.*)$', re.IGNORECASE)
_OUTAGE_RE = re.compile(r'^Електроенергії\s+немає\s+(.+)$', re.IGNORECASE)
_LIGHT_RE = re.compile(r'^Електроенергія\s+є\.?$', re.IGNORECASE)


def _lines(raw_html: str) -> list[str]:
  tree = LexborHTMLParser(raw_html)
  root = tree.body or tree.root
  if root is None:
    return []
  text = root.text(separator='\n')
  return [line for line in (normalize(raw) for raw in text.splitlines()) if line]


def parse_item(item: dict[str, Any], source_url: str) -> DaySchedule | None:
  """Графік з пункту меню. None, якщо пункт порожній (графік ще не опубліковано)."""
  raw_html = item.get('rawHtml') or ''
  lines = _lines(raw_html)
  if not lines:
    if item.get('imageUrl'):
      raise ParseError(f'Графік у {source_url} лише картинкою, тексту немає')
    return None

  text = '\n'.join(lines)
  date_match = _DATE_RE.search(text)
  if date_match is None:
    raise ParseError(f'Немає дати графіка у {source_url}')
  try:
    date = dt.date(int(date_match[3]), int(date_match[2]), int(date_match[1]))
  except ValueError as error:
    raise ParseError(f'Некоректна дата графіка: {date_match[0]}') from error

  queues: dict[str, list[Interval]] = {}
  for line in lines:
    group = _GROUP_RE.match(line)
    if group is None:
      continue
    code, rest = group[1], group[2].strip()
    if code in queues:
      raise ParseError(f'Група {code} повторюється: {line!r}')
    if _LIGHT_RE.match(rest):
      queues[code] = []
      continue
    outage = _OUTAGE_RE.match(rest)
    if outage is None:
      raise ParseError(f'Невідомий формат рядка: {line!r}')
    queues[code] = parse_time_ranges(outage[1], line)

  missing = QUEUE_CODES - set(queues)
  if missing:
    raise ParseError(f'Графік на {date} неповний, немає груп: {", ".join(sorted(missing))}')
  unknown = set(queues) - QUEUE_CODES
  if unknown:
    raise ParseError(f'Невідомі групи у графіку на {date}: {", ".join(sorted(unknown))}')
  return DaySchedule(date, queues, source_url, text)


@register
class LoeProvider(ScheduleProvider):
  key = 'loe'
  # Відомі id пунктів «Today» і «Tomorrow»; оновлюються з меню, якщо змінились
  item_ids: ClassVar[dict[str, int]] = {'Today': 238, 'Tomorrow': 256}

  def today(self) -> dt.date:
    return dt.datetime.now(TIMEZONE).date()

  async def _discover_ids(self) -> None:
    menu = await fetch_json(self.http, MENU_URL)
    try:
      items = menu['hydra:member'][0]['menuItems']
      found = {item['name']: int(item['id']) for item in items if item['name'] in self.item_ids}
    except (KeyError, IndexError, TypeError, ValueError) as error:
      raise ParseError('Неочікувана структура меню api.loe.lviv.ua') from error
    if set(found) != set(self.item_ids):
      raise ParseError(f'У меню api.loe.lviv.ua немає пунктів {sorted(self.item_ids)}')
    logger.info('Оновлено id пунктів меню Львівобленерго: %s', found)
    type(self).item_ids = found

  async def _items(self) -> dict[str, dict[str, Any]]:
    async def load() -> dict[str, dict[str, Any]]:
      return {
        name: await fetch_json(self.http, f'{API_URL}/api/menu_items/{item_id}')
        for name, item_id in self.item_ids.items()
      }

    try:
      items = await load()
    except FetchError as error:
      if 'HTTP 404' not in str(error):
        raise
      await self._discover_ids()
      items = await load()
    for name, item in items.items():
      if not isinstance(item, dict) or item.get('name') != name:
        # id тепер належить іншому пункту меню
        await self._discover_ids()
        return await load()
    return items

  async def fetch(self) -> list[DaySchedule]:
    today = self.today()
    items = await self._items()
    days: dict[dt.date, DaySchedule] = {}
    for name in ('Today', 'Tomorrow'):
      url = f'{API_URL}/api/menu_items/{self.item_ids[name]}'
      try:
        day = parse_item(items[name], url)
      except ParseError:
        if name == 'Today':
          raise
        # Завтрашній графік іноді спершу з'являється картинкою: чекаємо на текст
        logger.warning('Графік Львова на завтра поки не розібрати', exc_info=True)
        continue
      if day is not None and day.date >= today:
        days[day.date] = day
    if today not in days:
      raise ParseError(f'Немає графіка Львова на сьогодні ({today})')
    return [days[date] for date in sorted(days)]
