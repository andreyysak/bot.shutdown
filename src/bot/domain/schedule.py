"""Графік відключень у незалежному від джерела вигляді."""

import datetime as dt
from dataclasses import dataclass, field

MINUTES_IN_DAY = 1440


def format_minute(minute: int) -> str:
  """1020 -> «17:00», 1440 -> «24:00»."""
  hours, minutes = divmod(minute, 60)
  return f'{hours:02d}:{minutes:02d}'


@dataclass(frozen=True, order=True, slots=True)
class Interval:
  """Відключення з start_minute до end_minute від початку доби в часовому поясі міста.

  Кінець не входить в інтервал; 1440 означає кінець доби («24:00»).
  """

  start_minute: int
  end_minute: int

  def __post_init__(self) -> None:
    if not 0 <= self.start_minute < self.end_minute <= MINUTES_IN_DAY:
      raise ValueError(f'Некоректний інтервал: {self.start_minute}–{self.end_minute}')

  @property
  def duration(self) -> int:
    return self.end_minute - self.start_minute

  def __str__(self) -> str:
    return f'{format_minute(self.start_minute)}–{format_minute(self.end_minute)}'


@dataclass(frozen=True, slots=True)
class DaySchedule:
  """Графік міста на одну дату: код підчерги («1.1») -> інтервали відключень.

  Підчерга з порожнім списком означає, що для неї відключень немає. Підчерги, якої немає
  в словнику, джерело не описало, і висновків про неї робити не можна.
  """

  date: dt.date
  queues: dict[str, list[Interval]]
  source_url: str
  raw_text: str = field(repr=False)
