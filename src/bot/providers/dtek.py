"""ДТЕК (Одеса, Київ, Дніпро, Донеччина): сторінка /ua/shutdowns на сайті dtek-*.com.ua.

Графік вбудовано в сторінку як JavaScript:

  DisconSchedule.fact = {"data": {"<unix-час опівночі за Києвом>": {"GPV1.1": {"1": "yes", ...}}},
                         "update": "07.12.2026 21:21", "today": 1796594400}

Для кожної групи 24 години ("1" це 00:00–01:00): yes світло є, no світла немає,
first немає перші 30 хв, second немає другі 30 хв. Значення maybe/mfirst/msecond бувають
лише в тижневому прогнозі DisconSchedule.preset, у фактичному графіку це помилка.

Сайти за Incapsula: замість сторінки буває JS-заглушка. Це FetchError, а не порожній графік.
Кожне підприємство ДТЕК це окремий підклас з власним key і base_url.
"""

import datetime as dt
import json
import logging
import re
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

from bot.domain.schedule import DaySchedule, Interval
from bot.providers.base import FetchError, ParseError, ScheduleProvider
from bot.providers.common import fetch_text, merge_intervals
from bot.providers.registry import register

logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo('Europe/Kyiv')
QUEUE_CODES = frozenset(f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2))
# Браузерні заголовки: на «ботівський» User-Agent Incapsula частіше відповідає заглушкою
HEADERS = {
  'User-Agent': (
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/131.0 Safari/537.36'
  ),
  'Accept': 'text/html,application/xhtml+xml',
  'Accept-Language': 'uk-UA,uk;q=0.9',
}

_FACT_RE = re.compile(r'DisconSchedule\.fact\s*=\s*')
_GROUP_RE = re.compile(r'^GPV(\d+\.\d+)$')
# Хвилини без світла всередині години
_HOUR_OUTAGE = {'yes': None, 'no': (0, 60), 'first': (0, 30), 'second': (30, 60)}


def _extract_fact(html: str, url: str) -> dict[str, Any]:
  match = _FACT_RE.search(html)
  if match is None:
    if '_Incapsula_Resource' in html:
      raise FetchError(f'{url}: захист Incapsula повернув заглушку замість сторінки')
    raise ParseError(f'{url}: на сторінці немає DisconSchedule.fact')
  try:
    fact, _ = json.JSONDecoder().raw_decode(html, match.end())
  except ValueError as error:
    raise ParseError(f'{url}: DisconSchedule.fact не є коректним JSON') from error
  if not isinstance(fact, dict) or not isinstance(fact.get('data'), dict):
    raise ParseError(f'{url}: неочікувана структура DisconSchedule.fact')
  return fact


def _parse_queue(code: str, hours: Any, url: str) -> list[Interval]:
  if not isinstance(hours, dict) or set(hours) != {str(h) for h in range(1, 25)}:
    raise ParseError(f'{url}: черга {code} має не 24 години')
  intervals = []
  for hour in range(1, 25):
    value = hours[str(hour)]
    if value not in _HOUR_OUTAGE:
      raise ParseError(f'{url}: невідоме значення {value!r} для черги {code}, година {hour}')
    outage = _HOUR_OUTAGE[value]
    if outage is not None:
      start = (hour - 1) * 60
      intervals.append(Interval(start + outage[0], start + outage[1]))
  return merge_intervals(intervals)


def parse_page(html: str, url: str) -> list[DaySchedule]:
  fact = _extract_fact(html, url)
  days = []
  for timestamp, groups in fact['data'].items():
    try:
      date = dt.datetime.fromtimestamp(int(timestamp), TIMEZONE).date()
    except (TypeError, ValueError, OverflowError) as error:
      raise ParseError(f'{url}: некоректний ключ дня {timestamp!r}') from error
    if not isinstance(groups, dict):
      raise ParseError(f'{url}: неочікувана структура графіка на {date}')
    queues = {}
    for name, hours in groups.items():
      group = _GROUP_RE.match(name)
      if group is None:
        raise ParseError(f'{url}: невідома група {name!r}')
      queues[group[1]] = _parse_queue(group[1], hours, url)
    missing = QUEUE_CODES - set(queues)
    if missing:
      raise ParseError(f'{url}: графік на {date} неповний, немає черг {", ".join(sorted(missing))}')
    raw = json.dumps(
      {'update': fact.get('update'), 'data': groups}, ensure_ascii=False, sort_keys=True
    )
    days.append(DaySchedule(date, queues, url, raw))
  if not days:
    raise ParseError(f'{url}: у DisconSchedule.fact немає жодного дня')
  return sorted(days, key=lambda day: day.date)


class DtekProvider(ScheduleProvider):
  """Спільна логіка сайтів ДТЕК; підкласи задають key і base_url."""

  base_url: ClassVar[str]

  def today(self) -> dt.date:
    return dt.datetime.now(TIMEZONE).date()

  async def fetch(self) -> list[DaySchedule]:
    url = f'{self.base_url}/ua/shutdowns'
    days = [day for day in parse_page(await fetch_text(self.http, url, headers=HEADERS), url)]
    today = self.today()
    current = [day for day in days if day.date >= today]
    if not any(day.date == today for day in current):
      raise ParseError(f'{url}: немає графіка на сьогодні ({today})')
    return current


@register
class DtekOdesaProvider(DtekProvider):
  key = 'dtek_oem'
  base_url = 'https://www.dtek-oem.com.ua'
