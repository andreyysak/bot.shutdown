from collections.abc import Sequence
from itertools import groupby

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
  InlineKeyboardButton,
  InlineKeyboardMarkup,
  KeyboardButton,
  ReplyKeyboardMarkup,
)

from bot.db.models import City, Queue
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


def cities(items: Sequence[City]) -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(
    inline_keyboard=[
      [InlineKeyboardButton(text=city.name, callback_data=CityCallback(city_id=city.id).pack())]
      for city in items
    ]
  )


def queues(items: Sequence[Queue], city_id: int, lookup_url: str | None) -> InlineKeyboardMarkup:
  # Підчерги однієї черги в одному рядку: 1.1 1.2 / 2.1 2.2 / ...
  rows = [
    [
      InlineKeyboardButton(text=queue.code, callback_data=QueueCallback(queue_id=queue.id).pack())
      for queue in group
    ]
    for _, group in groupby(items, key=lambda queue: queue.code.split('.')[0])
  ]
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
