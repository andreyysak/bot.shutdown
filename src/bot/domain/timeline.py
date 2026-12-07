"""Поточний стан за графіком і наступна зміна з урахуванням переходу через північ.

Хвилини тут «абсолютні» від початку сьогоднішньої доби: 0–1440 це сьогодні, 1440–2880 завтра.
Усе в настінному часі міста; реальні проміжки часу рахуються через UTC у local_datetime.
"""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from bot.domain.schedule import MINUTES_IN_DAY, Interval


def merged_timeline(
  today: Sequence[Interval], tomorrow: Sequence[Interval] | None
) -> list[tuple[int, int]]:
  """Відключення сьогодні й завтра одним списком; суміжні (23:00–24:00 + 00:00–02:00) зливаються."""
  spans = [(i.start_minute, i.end_minute) for i in sorted(today)]
  spans += [
    (i.start_minute + MINUTES_IN_DAY, i.end_minute + MINUTES_IN_DAY) for i in sorted(tomorrow or [])
  ]
  merged: list[tuple[int, int]] = []
  for start, end in spans:
    if merged and start <= merged[-1][1]:
      merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    else:
      merged.append((start, end))
  return merged


@dataclass(frozen=True, slots=True)
class Status:
  """outage: зараз відключення за графіком.

  change_at: абсолютна хвилина наступної зміни стану або None, якщо за відомими графіками
  змін більше немає. known: False, коли зміна припадає на кінець відомих даних
  (наприклад, відключення до 24:00, а графіка на завтра ще немає).
  """

  outage: bool
  change_at: int | None
  known: bool = True


def status_at(
  today: Sequence[Interval], tomorrow: Sequence[Interval] | None, minute: int
) -> Status:
  """Стан на хвилину сьогоднішньої доби (0–1439). Початок інтервалу входить, кінець ні."""
  horizon = 2 * MINUTES_IN_DAY if tomorrow is not None else MINUTES_IN_DAY
  for start, end in merged_timeline(today, tomorrow):
    if start <= minute < end:
      return Status(outage=True, change_at=end, known=end < horizon)
    if start > minute:
      return Status(outage=False, change_at=start)
  return Status(outage=False, change_at=None)


def local_minute(now: dt.datetime, tz: ZoneInfo) -> tuple[dt.date, int]:
  local = now.astimezone(tz)
  return local.date(), local.hour * 60 + local.minute


def local_datetime(date: dt.date, minute: int, tz: ZoneInfo) -> dt.datetime:
  """Момент абсолютної хвилини доби date у часовому поясі міста."""
  day = date + dt.timedelta(days=minute // MINUTES_IN_DAY)
  hours, minutes = divmod(minute % MINUTES_IN_DAY, 60)
  return dt.datetime(day.year, day.month, day.day, hours, minutes, tzinfo=tz)


def minutes_until(now: dt.datetime, date: dt.date, minute: int, tz: ZoneInfo) -> int:
  """Реальні хвилини до моменту (через UTC, тож переведення годинника враховано), вгору."""
  seconds = local_datetime(date, minute, tz).astimezone(dt.UTC) - now.astimezone(dt.UTC)
  return max(0, -(-int(seconds.total_seconds()) // 60))
