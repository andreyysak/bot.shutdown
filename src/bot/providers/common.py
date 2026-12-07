"""Спільні помічники провайдерів: HTTP з повторами, нормалізація тексту, розбір часу.

Це не провайдер (немає @register): registry імпортує модуль, але нічого не реєструє.
"""

import asyncio
import datetime as dt
import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

import httpx

from bot.domain.schedule import MINUTES_IN_DAY, Interval
from bot.providers.base import FetchError, ParseError

USER_AGENT = 'Mozilla/5.0 (compatible; shutdown-bot/0.1; power outage schedule notifier)'
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
ATTEMPTS = 3
RETRY_DELAY_SECONDS = 2.0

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

DASHES = '‐‑‒–—―−'
_DASH_RE = re.compile(f'[{DASHES}]')
_SPACE_RE = re.compile(r'[ \t   ]+')
# «08:00-12:00», «08:00 – 12:00», «з 08:00 до 12:00», «08.00-12.00»
_RANGE_RE = re.compile(
  r'(?:\bз\s+)?(\d{1,2})[:.](\d{2})\s*(?:-|до\b)\s*(\d{1,2})[:.](\d{2})', re.IGNORECASE
)
_LEFTOVER_RE = re.compile(r'\b(?:з|і|та|й)\b|[\s,;.]', re.IGNORECASE)


async def fetch_text(
  http: httpx.AsyncClient, url: str, *, headers: Mapping[str, str] | None = None
) -> str:
  """GET з повторами на 5xx і мережевих помилках. 4xx одразу дає FetchError."""
  last_error: Exception | None = None
  for attempt in range(1, ATTEMPTS + 1):
    try:
      response = await http.get(
        url,
        headers={'User-Agent': USER_AGENT, **(headers or {})},
        timeout=TIMEOUT,
        follow_redirects=True,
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


async def fetch_json(
  http: httpx.AsyncClient, url: str, *, headers: Mapping[str, str] | None = None
) -> Any:
  text = await fetch_text(http, url, headers={'Accept': 'application/json', **(headers or {})})
  try:
    return json.loads(text)
  except ValueError as error:
    # Замість JSON часто приходить HTML-заглушка захисту від ботів
    raise FetchError(f'{url} повернув не JSON: {text[:80]!r}') from error


def normalize(text: str) -> str:
  """Однакові тире й пробіли, без зайвих пробілів по краях."""
  return _SPACE_RE.sub(' ', _DASH_RE.sub('-', text)).strip()


def to_minute(hours: str | int, minutes: str | int, line: str) -> int:
  h, m = int(hours), int(minutes)
  if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m != 0):
    raise ParseError(f'Некоректний час у рядку: {line!r}')
  return h * 60 + m


def merge_intervals(intervals: Iterable[Interval]) -> list[Interval]:
  """Сортує й зливає інтервали, що перетинаються або стикаються."""
  merged: list[Interval] = []
  for interval in sorted(intervals):
    if merged and interval.start_minute <= merged[-1].end_minute:
      last = merged[-1]
      merged[-1] = Interval(last.start_minute, max(last.end_minute, interval.end_minute))
    else:
      merged.append(interval)
  return merged


def parse_time_ranges(text: str, line: str | None = None) -> list[Interval]:
  """Усі проміжки часу з тексту, злиті й відсортовані.

  Будь-які цифри поза розпізнаними проміжками дають ParseError: краще помилка й алерт,
  ніж мовчки загублена година відключення.
  """
  line = text if line is None else line
  normalized = normalize(text)
  intervals = []
  for match in _RANGE_RE.finditer(normalized):
    start = to_minute(match[1], match[2], line)
    end = to_minute(match[3], match[4], line)
    if end == 0 and start > 0:
      end = MINUTES_IN_DAY  # «22:00-00:00» означає до кінця доби
    if not 0 <= start < end <= MINUTES_IN_DAY:
      raise ParseError(f'Некоректний інтервал у рядку: {line!r}')
    intervals.append(Interval(start, end))
  leftover = _LEFTOVER_RE.sub('', _RANGE_RE.sub('', normalized))
  if leftover or not intervals:
    raise ParseError(f'Не вдалося розібрати години у рядку: {line!r}')
  return merge_intervals(intervals)


def guess_year(day: int, month: int, today: dt.date) -> dt.date:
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
