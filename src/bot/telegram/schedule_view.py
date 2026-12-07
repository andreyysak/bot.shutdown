"""Текст графіка підчерги на день."""

import datetime as dt
from html import escape

from bot.services.views import QueueDay

WEEKDAYS = ['понеділок', 'вівторок', 'середа', 'четвер', "п'ятниця", 'субота', 'неділя']


def _hours(minutes: int) -> str:
  hours, rest = divmod(minutes, 60)
  if rest == 0:
    return f'{hours} год'
  return f'{hours} год {rest} хв' if hours else f'{rest} хв'


def _day_title(date: dt.date, today: dt.date) -> str:
  prefix = {0: 'Сьогодні', 1: 'Завтра'}.get((date - today).days)
  name = f'{date:%d.%m}, {WEEKDAYS[date.weekday()]}'
  return f'{prefix}, {name}' if prefix else name.capitalize()


def queue_day_text(day: QueueDay, today: dt.date, queue_code: str, label: str | None) -> str:
  title = f'📅 <b>{_day_title(day.date, today)}</b>\nПідчерга {escape(queue_code)}'
  if label:
    title += f' · {escape(label)}'

  if day.intervals is None:
    return f'{title}\n\nГрафіка на цей день ще немає. Я надішлю його, щойно він з’явиться.'
  if not day.intervals:
    return f'{title}\n\n✅ Відключень не заплановано.'

  lines = [f'🔴 {interval} ({_hours(interval.duration)})' for interval in day.intervals]
  total = sum(interval.duration for interval in day.intervals)
  return f'{title}\n\n' + '\n'.join(lines) + f'\n\nБез світла загалом: {_hours(total)}'
