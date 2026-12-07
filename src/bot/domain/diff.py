"""Порівняння графіків: хеш нормалізованих даних і зміни по кожній підчерзі."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from bot.domain.schedule import DaySchedule, Interval

# Змінюється, якщо змінюється сам спосіб нормалізації: тоді всі графіки вважатимуться новими
HASH_FORMAT = 'v1'

Queues = Mapping[str, Sequence[Interval]]


def content_hash(schedule: DaySchedule) -> str:
  """SHA-256 від дати й інтервалів. Джерело, сирий текст і порядок рядків не впливають."""
  data = {
    'format': HASH_FORMAT,
    'date': schedule.date.isoformat(),
    'queues': {
      code: [[i.start_minute, i.end_minute] for i in sorted(intervals)]
      for code, intervals in sorted(schedule.queues.items())
    },
  }
  encoded = json.dumps(data, separators=(',', ':'), sort_keys=True).encode()
  return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class QueueDiff:
  """Зміни однієї підчерги. shifted: пари (було, стало) для інтервалів, що перекриваються."""

  code: str
  added: list[Interval] = field(default_factory=list)
  removed: list[Interval] = field(default_factory=list)
  shifted: list[tuple[Interval, Interval]] = field(default_factory=list)

  @property
  def is_empty(self) -> bool:
    return not (self.added or self.removed or self.shifted)


def _overlaps(a: Interval, b: Interval) -> bool:
  return a.start_minute < b.end_minute and b.start_minute < a.end_minute


def diff_queue(code: str, old: Sequence[Interval], new: Sequence[Interval]) -> QueueDiff:
  old_only = sorted(set(old) - set(new))
  new_only = sorted(set(new) - set(old))

  shifted: list[tuple[Interval, Interval]] = []
  for before in list(old_only):
    after = next((candidate for candidate in new_only if _overlaps(before, candidate)), None)
    if after is not None:
      shifted.append((before, after))
      old_only.remove(before)
      new_only.remove(after)

  return QueueDiff(code=code, added=new_only, removed=old_only, shifted=shifted)


def diff_schedules(old: Queues | None, new: Queues) -> dict[str, QueueDiff]:
  """Змінені підчерги. Підчергу, якої немає в новому графіку, джерело не описало: її пропускаємо."""
  old = old or {}
  changes = {}
  for code in sorted(new):
    diff = diff_queue(code, old.get(code, []), new[code])
    if not diff.is_empty:
      changes[code] = diff
  return changes
