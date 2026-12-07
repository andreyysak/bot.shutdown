"""Текстове представлення графіка (parse_mode=HTML). Чисті функції: дані + now -> текст."""

import datetime as dt
from collections.abc import Sequence
from html import escape
from zoneinfo import ZoneInfo

from bot.domain.schedule import MINUTES_IN_DAY, Interval, format_minute
from bot.domain.timeline import local_minute, minutes_until, status_at
from bot.services.views import ScheduleCard

WEEKDAYS = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'нд']
STALE_AFTER = dt.timedelta(minutes=30)
NOTE = 'ℹ️ Графік є планом: можливі аварійні відключення поза ним.'
LABEL_ICONS = {'Дім': '🏠', 'Робота': '🏢'}


def duration(minutes: int) -> str:
  hours, rest = divmod(minutes, 60)
  if not hours:
    return f'{rest} хв'
  return f'{hours} год {rest} хв' if rest else f'{hours} год'


def _clock(minute: int) -> str:
  """Абсолютна хвилина як час; наступна доба позначається словом «завтра»."""
  if minute == MINUTES_IN_DAY:
    return '24:00'
  suffix = ' завтра' if minute > MINUTES_IN_DAY else ''
  return format_minute(minute % MINUTES_IN_DAY) + suffix


def _day_title(date: dt.date, today: dt.date) -> str:
  prefix = {0: 'Сьогодні', 1: 'Завтра', -1: 'Вчора'}.get((date - today).days)
  name = f'{WEEKDAYS[date.weekday()]} {date:%d.%m}'
  return f'{prefix}, {name}' if prefix else name


def _header(card: ScheduleCard) -> str:
  icon = LABEL_ICONS.get(card.label or '', '📍')
  parts = [escape(card.label)] if card.label else []
  parts += [escape(card.city_name), f'підчерга {escape(card.queue_code)}']
  return f'{icon} <b>{" · ".join(parts)}</b>'


def _status_lines(card: ScheduleCard, now: dt.datetime, tz: ZoneInfo, minute: int) -> list[str]:
  assert card.intervals is not None
  status = status_at(card.intervals, card.next_day, minute)
  if status.outage:
    lines = ['🔴 Зараз світла <b>немає</b> (за графіком)']
    assert status.change_at is not None
    if not status.known:
      lines.append('⏳ Відключення до кінця доби, графіка на завтра ще немає')
    else:
      left = minutes_until(now, card.date, status.change_at, tz)
      lines.append(f'⏳ Увімкнення о {_clock(status.change_at)}, через {duration(left)}')
    return lines

  lines = ['💡 Зараз світло <b>є</b> (за графіком)']
  if status.change_at is not None:
    left = minutes_until(now, card.date, status.change_at, tz)
    lines.append(f'⏳ Вимкнення о {_clock(status.change_at)}, через {duration(left)}')
  elif card.next_day is None:
    lines.append('До кінця доби відключень за графіком немає')
  else:
    lines.append('До кінця завтрашнього дня відключень за графіком немає')
  return lines


def _interval_lines(card: ScheduleCard, minute: int | None) -> list[str]:
  assert card.intervals is not None
  # Відключення, що триває після півночі: 00:00–… наступного дня
  continuation = next((i for i in card.next_day or [] if i.start_minute == 0), None)
  lines = []
  for interval in card.intervals:
    line = f'⬛ {format_minute(interval.start_minute)} – {format_minute(interval.end_minute)}'
    line += f'  ({duration(interval.duration)})'
    if interval.end_minute == MINUTES_IN_DAY and continuation is not None:
      line += f', далі до {format_minute(continuation.end_minute)} завтра'
    if minute is not None:
      if interval.end_minute <= minute:
        line += ' ✓ минуло'
      elif interval.start_minute <= minute:
        line += ' ⬅️ зараз'
    lines.append(line)
  return lines


def render_day(card: ScheduleCard, now: dt.datetime) -> str:
  tz = ZoneInfo(card.timezone)
  today, minute = local_minute(now, tz)
  lines = [_header(card), f'📅 {_day_title(card.date, today)}', '']

  if card.intervals is None:
    lines.append('Графік на цей день ще не опубліковано. Я надішлю його, щойно він з’явиться.')
  elif not card.intervals:
    lines.append('✅ Відключень не заплановано.')
  else:
    is_today = card.date == today
    if is_today:
      lines += _status_lines(card, now, tz, minute)
      lines.append('')
    lines += _interval_lines(card, minute if is_today else None)
    outage = sum(i.duration for i in card.intervals)
    lines += [
      '',
      f'Без світла: {duration(outage)} · Зі світлом: {duration(MINUTES_IN_DAY - outage)}',
    ]

  lines += _checked_lines(card.checked_at, now, tz)
  lines += ['', NOTE]
  return '\n'.join(lines)


def _checked_lines(checked_at: dt.datetime | None, now: dt.datetime, tz: ZoneInfo) -> list[str]:
  if checked_at is None:
    return []
  local = checked_at.astimezone(tz)
  when = f'{local:%H:%M}' if local.date() == now.astimezone(tz).date() else f'{local:%d.%m %H:%M}'
  if now - checked_at > STALE_AFTER:
    return [f'⚠️ Дані могли застаріти: остання успішна перевірка о {when}']
  return [f'🔄 Перевірено о {when}']


def intervals_line(intervals: Sequence[Interval]) -> str:
  if not intervals:
    return 'без відключень'
  return ', '.join(str(interval) for interval in intervals)


def render_changes(old: Sequence[Interval] | None, new: Sequence[Interval]) -> str:
  """Режим diff для сповіщень: «Було → Стало»."""
  if old is None:
    return f'Стало: {intervals_line(new)}'
  return f'Було: <s>{intervals_line(old)}</s>\nСтало: <b>{intervals_line(new)}</b>'
