import re
from collections.abc import Callable, Sequence
from itertools import groupby

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
  InlineKeyboardButton,
  InlineKeyboardMarkup,
  KeyboardButton,
  ReplyKeyboardMarkup,
)

from bot.db.models import City, Queue, Subscription
from bot.telegram import texts


def main_menu() -> ReplyKeyboardMarkup:
  return ReplyKeyboardMarkup(
    keyboard=[
      [KeyboardButton(text=texts.BUTTON_MY_SCHEDULE)],
      [KeyboardButton(text=texts.BUTTON_MY_LOCATIONS), KeyboardButton(text=texts.BUTTON_SETTINGS)],
    ],
    resize_keyboard=True,
    is_persistent=True,
  )


def cancel_menu() -> ReplyKeyboardMarkup:
  return ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=texts.BUTTON_CANCEL)]], resize_keyboard=True
  )


# Callback-и несуть id, тож кнопки працюють і після рестарту бота (стан діалогу в пам'яті)


class CityCallback(CallbackData, prefix='city'):
  city_id: int


class QueueCallback(CallbackData, prefix='queue'):
  queue_id: int


class LabelCallback(CallbackData, prefix='label'):
  queue_id: int
  label: str


class BackCallback(CallbackData, prefix='back'):
  to: str
  city_id: int = 0


ADD_LOCATION = 'add_location'


UKRAINIAN_ALPHABET = "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя'-"
CITY_COLUMNS = 2


def alphabetical_key(name: str) -> list[int]:
  """Порядок української абетки (звичайне сортування ставить «І» перед «А»)."""
  order = {letter: index for index, letter in enumerate(UKRAINIAN_ALPHABET)}
  return [order.get(letter, len(order) + ord(letter)) for letter in name.lower().replace('’', "'")]


def natural_key(code: str) -> list[tuple[int, str]]:
  """«2.1» перед «10.1»: числові частини порівнюються як числа."""
  return [(int(part), '') if part.isdigit() else (0, part) for part in re.split(r'(\d+)', code)]


def cities(items: Sequence[City]) -> InlineKeyboardMarkup:
  buttons = [
    InlineKeyboardButton(text=city.name, callback_data=CityCallback(city_id=city.id).pack())
    for city in sorted(items, key=lambda city: alphabetical_key(city.name))
  ]
  rows = [buttons[i : i + CITY_COLUMNS] for i in range(0, len(buttons), CITY_COLUMNS)]
  return InlineKeyboardMarkup(inline_keyboard=rows)


def _queue_rows(
  items: Sequence[Queue], data: Callable[[Queue], str]
) -> list[list[InlineKeyboardButton]]:
  # Підчерги однієї черги в одному рядку: 1.1 1.2 / 2.1 2.2 / ...; коди без крапки по 4 в ряд
  ordered = sorted(items, key=lambda queue: natural_key(queue.code))
  if not all('.' in queue.code for queue in ordered):
    return [
      [InlineKeyboardButton(text=q.code, callback_data=data(q)) for q in ordered[i : i + 4]]
      for i in range(0, len(ordered), 4)
    ]
  return [
    [InlineKeyboardButton(text=queue.code, callback_data=data(queue)) for queue in group]
    for _, group in groupby(ordered, key=lambda queue: queue.code.split('.')[0])
  ]


def queues(items: Sequence[Queue], city_id: int, lookup_url: str | None) -> InlineKeyboardMarkup:
  rows = _queue_rows(items, lambda queue: QueueCallback(queue_id=queue.id).pack())
  if lookup_url:
    rows.append([InlineKeyboardButton(text=texts.BUTTON_UNKNOWN_QUEUE, url=lookup_url)])
  rows.append(
    [InlineKeyboardButton(text=texts.BUTTON_BACK, callback_data=BackCallback(to='cities').pack())]
  )
  return InlineKeyboardMarkup(inline_keyboard=rows)


def labels(queue_id: int, city_id: int) -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(
    inline_keyboard=[
      [
        InlineKeyboardButton(
          text=texts.BUTTON_LABEL_HOME,
          callback_data=LabelCallback(queue_id=queue_id, label='home').pack(),
        ),
        InlineKeyboardButton(
          text=texts.BUTTON_LABEL_WORK,
          callback_data=LabelCallback(queue_id=queue_id, label='work').pack(),
        ),
      ],
      [
        InlineKeyboardButton(
          text=texts.BUTTON_BACK,
          callback_data=BackCallback(to='queues', city_id=city_id).pack(),
        )
      ],
    ]
  )


def add_location() -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(
    inline_keyboard=[
      [InlineKeyboardButton(text=texts.BUTTON_ADD_LOCATION, callback_data=ADD_LOCATION)]
    ]
  )


class LocationCallback(CallbackData, prefix='loc'):
  action: str
  sub_id: int = 0
  value: int = 0


class SettingsCallback(CallbackData, prefix='settings'):
  action: str


def _loc(text: str, action: str, sub_id: int = 0, value: int = 0) -> InlineKeyboardButton:
  data = LocationCallback(action=action, sub_id=sub_id, value=value).pack()
  return InlineKeyboardButton(text=text, callback_data=data)


def _settings(text: str, action: str) -> InlineKeyboardButton:
  return InlineKeyboardButton(text=text, callback_data=SettingsCallback(action=action).pack())


def locations(items: Sequence[Subscription], can_add: bool) -> InlineKeyboardMarkup:
  rows = [
    [_loc(f'📍 {item.label or "Без назви"} · {item.queue.code}', 'open', item.id)] for item in items
  ]
  if can_add:
    rows.append([InlineKeyboardButton(text=texts.BUTTON_ADD_LOCATION, callback_data=ADD_LOCATION)])
  return InlineKeyboardMarkup(inline_keyboard=rows)


def location_card(item: Subscription) -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(
    inline_keyboard=[
      [
        _loc(texts.button_notify(item.notify_changes), 'notify', item.id),
        _loc(texts.button_reminder(item.remind_minutes), 'remind', item.id),
      ],
      [
        _loc(texts.BUTTON_RENAME, 'rename', item.id),
        _loc(texts.BUTTON_CHANGE_QUEUE, 'queue', item.id),
      ],
      [_loc(texts.BUTTON_DELETE, 'delete', item.id)],
      [_loc(texts.BUTTON_TO_LIST, 'list')],
    ]
  )


def change_queue(item: Subscription, items: Sequence[Queue]) -> InlineKeyboardMarkup:
  rows = _queue_rows(
    [queue for queue in items if queue.id != item.queue_id],
    lambda queue: LocationCallback(action='setq', sub_id=item.id, value=queue.id).pack(),
  )
  rows.append([_loc(texts.BUTTON_BACK, 'open', item.id)])
  return InlineKeyboardMarkup(inline_keyboard=rows)


def confirm_delete_location(item: Subscription) -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(
    inline_keyboard=[
      [
        _loc(texts.BUTTON_CONFIRM_DELETE, 'delete_ok', item.id),
        _loc(texts.BUTTON_KEEP, 'open', item.id),
      ]
    ]
  )


def settings(quiet_hours: bool) -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(
    inline_keyboard=[
      [_settings(texts.button_quiet_hours(quiet_hours), 'quiet')],
      [_loc(texts.BUTTON_LOCATIONS, 'list')],
      [_settings(texts.BUTTON_DELETE_ME, 'delete_me')],
    ]
  )


def confirm_delete_me() -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(
    inline_keyboard=[
      [
        _settings(texts.BUTTON_CONFIRM_DELETE_ME, 'delete_me_ok'),
        _settings(texts.BUTTON_KEEP, 'delete_me_no'),
      ]
    ]
  )


class ScheduleCallback(CallbackData, prefix='sched'):
  sub_id: int
  day: int = 0  # 0 сьогодні, 1 завтра


def _sched(text: str, sub_id: int, day: int) -> InlineKeyboardButton:
  return InlineKeyboardButton(
    text=text, callback_data=ScheduleCallback(sub_id=sub_id, day=day).pack()
  )


def schedule(
  current: Subscription, items: Sequence[Subscription], day: int
) -> InlineKeyboardMarkup:
  def mark(text: str, selected: bool) -> str:
    return f'• {text} •' if selected else text

  rows = [
    [
      _sched(mark(texts.BUTTON_TODAY, day == 0), current.id, 0),
      _sched(mark(texts.BUTTON_TOMORROW, day == 1), current.id, 1),
    ],
    [_sched(texts.BUTTON_REFRESH, current.id, day)],
  ]
  # Перемикач локацій, якщо їх кілька
  others = [item for item in items if item.id != current.id]
  if others:
    rows += [
      [_sched(f'📍 {item.label or "Без назви"} · {item.queue.code}', item.id, day)]
      for item in others
    ]
  return InlineKeyboardMarkup(inline_keyboard=rows)
