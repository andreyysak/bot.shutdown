from types import SimpleNamespace
from typing import Any

from bot.telegram import keyboards
from bot.telegram.keyboards import QueueCallback

CITIES = [
  'Київ', 'Харків', 'Одеса', 'Дніпро', 'Запоріжжя', 'Львів', 'Кривий Ріг', 'Миколаїв',
  'Вінниця', 'Херсон', 'Полтава', 'Чернігів', 'Черкаси', 'Хмельницький', 'Чернівці',
  'Житомир', 'Суми', 'Рівне', 'Івано-Франківськ', 'Тернопіль', 'Кропивницький', 'Луцьк',
  'Ужгород', 'Краматорськ', 'Ірпінь',
]  # fmt: skip


def fake(**fields: Any) -> Any:
  return SimpleNamespace(**fields)


def texts(markup: Any) -> list[list[str]]:
  return [[button.text for button in row] for row in markup.inline_keyboard]


def test_25_cities_in_ukrainian_alphabetical_order_two_columns() -> None:
  markup = keyboards.cities([fake(id=i, name=name) for i, name in enumerate(CITIES)])

  rows = texts(markup)
  flat = [name for row in rows for name in row]
  assert len(rows) == 13 and all(len(row) == 2 for row in rows[:-1])
  assert flat[:4] == ['Вінниця', 'Дніпро', 'Житомир', 'Запоріжжя']
  # «І» після «И» і перед «Ї»/«Й»/«К», а не на початку списку
  assert flat.index('Івано-Франківськ') == 4 and flat[5:7] == ['Ірпінь', 'Київ']
  assert flat.index('Хмельницький') < flat.index('Черкаси') < flat.index('Чернівці')


def test_queue_codes_sorted_naturally() -> None:
  items = [fake(id=i, code=code) for i, code in enumerate(['10.1', '2.1', '1.2', '1.1', '2.2'])]

  rows = keyboards._queue_rows(items, lambda q: QueueCallback(queue_id=q.id).pack())

  assert [[b.text for b in row] for row in rows] == [['1.1', '1.2'], ['2.1', '2.2'], ['10.1']]


def test_queue_codes_without_subqueues() -> None:
  items = [fake(id=i, code=str(i)) for i in range(1, 7)]

  rows = keyboards._queue_rows(items, lambda q: QueueCallback(queue_id=q.id).pack())

  assert [[b.text for b in row] for row in rows] == [['1', '2', '3', '4'], ['5', '6']]
