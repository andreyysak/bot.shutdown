import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from bot.domain.schedule import Interval
from bot.domain.timeline import Status, merged_timeline, minutes_until, status_at
from bot.services.views import ScheduleCard
from bot.telegram.schedule_view import duration, render_changes, render_day

KYIV = ZoneInfo('Europe/Kyiv')
DAY = dt.date(2026, 11, 30)  # понеділок
TODAY = [Interval(660, 840), Interval(1020, 1260)]  # 11:00–14:00, 17:00–21:00


def at(hour: int, minute: int = 0, date: dt.date = DAY) -> dt.datetime:
  return dt.datetime(date.year, date.month, date.day, hour, minute, tzinfo=KYIV)


def card(
  intervals: list[Interval] | None = TODAY,
  next_day: list[Interval] | None = None,
  date: dt.date = DAY,
  checked_at: dt.datetime | None = None,
) -> ScheduleCard:
  return ScheduleCard(
    'Дім', 'Хмельницький', '1.1', 'Europe/Kyiv', date, intervals, next_day, checked_at
  )


# Стан і наступна зміна


@pytest.mark.parametrize(
  ('minute', 'expected'),
  [
    (0, Status(False, 660)),  # 00:00
    (659, Status(False, 660)),
    (660, Status(True, 840)),  # початок інтервалу входить
    (839, Status(True, 840)),
    (840, Status(False, 1020)),  # кінець не входить
    (1260, Status(False, None)),
    (1439, Status(False, None)),
  ],
)
def test_status_boundaries(minute: int, expected: Status) -> None:
  assert status_at(TODAY, None, minute) == expected


def test_outage_across_midnight_is_merged() -> None:
  today = [Interval(1380, 1440)]  # 23:00–24:00
  tomorrow = [Interval(0, 120), Interval(600, 660)]

  assert merged_timeline(today, tomorrow) == [(1380, 1560), (2040, 2100)]
  assert status_at(today, tomorrow, 1390) == Status(True, 1560)
  # Без графіка на завтра кінець невідомий
  assert status_at(today, None, 1390) == Status(True, 1440, known=False)
  # Наступне вимкнення вже завтра
  assert status_at([Interval(0, 60)], tomorrow, 600) == Status(False, 1440)


def test_minutes_until_across_dst() -> None:
  # Весна: 29.03.2026 о 03:00 стрілки на 04:00, від 01:00 до 06:00 минає 4 години
  spring = dt.date(2026, 3, 29)
  assert minutes_until(at(1, date=spring), spring, 360, KYIV) == 240
  # Осінь: 25.10.2026 о 04:00 стрілки на 03:00, від 01:00 до 06:00 минає 6 годин
  autumn = dt.date(2026, 10, 25)
  assert minutes_until(at(1, date=autumn), autumn, 360, KYIV) == 360
  # Через північ і секунди округлюються вгору
  now = dt.datetime(2026, 11, 30, 23, 59, 30, tzinfo=KYIV)
  assert minutes_until(now, DAY, 1440 + 120, KYIV) == 121


# Текст


def test_render_light_now() -> None:
  text = render_day(card(checked_at=at(15, 40)), at(15, 40))

  assert text.splitlines()[:8] == [
    '🏠 <b>Дім · Хмельницький · підчерга 1.1</b>',
    '📅 Сьогодні, пн 30.11',
    '',
    '💡 Зараз світло <b>є</b> (за графіком)',
    '⏳ Вимкнення о 17:00, через 1 год 20 хв',
    '',
    '⬛ 11:00 – 14:00  (3 год) ✓ минуло',
    '⬛ 17:00 – 21:00  (4 год)',
  ]
  assert 'Без світла: 7 год · Зі світлом: 17 год' in text
  assert '🔄 Перевірено о 15:40' in text
  assert text.endswith('ℹ️ Графік є планом: можливі аварійні відключення поза ним.')


def test_render_outage_now() -> None:
  text = render_day(card(), at(18, 15))

  assert '🔴 Зараз світла <b>немає</b> (за графіком)' in text
  assert '⏳ Увімкнення о 21:00, через 2 год 45 хв' in text
  assert '⬛ 17:00 – 21:00  (4 год) ⬅️ зараз' in text


def test_render_outage_until_midnight() -> None:
  today = [Interval(1320, 1440)]
  unknown = render_day(card(today), at(23, 0))
  assert 'Відключення до кінця доби, графіка на завтра ще немає' in unknown
  assert '⬛ 22:00 – 24:00  (2 год) ⬅️ зараз' in unknown

  known = render_day(card(today, next_day=[Interval(0, 90)]), at(23, 0))
  assert '⏳ Увімкнення о 01:30 завтра, через 2 год 30 хв' in known
  assert '⬛ 22:00 – 24:00  (2 год), далі до 01:30 завтра ⬅️ зараз' in known


def test_render_after_last_outage() -> None:
  assert 'До кінця доби відключень за графіком немає' in render_day(card(), at(22))
  text = render_day(card(next_day=[Interval(480, 600)]), at(22))
  assert '⏳ Вимкнення о 08:00 завтра, через 10 год' in text


def test_render_tomorrow_has_no_current_state() -> None:
  text = render_day(card(date=DAY + dt.timedelta(days=1)), at(20))

  assert '📅 Завтра, вт 01.12' in text
  assert 'Зараз' not in text and 'минуло' not in text


def test_render_states() -> None:
  assert 'Графік на цей день ще не опубліковано' in render_day(card(None), at(10))
  assert '✅ Відключень не заплановано.' in render_day(card([]), at(10))
  stale = render_day(card(checked_at=at(9, 0)), at(10, 0))
  assert '⚠️ Дані могли застаріти: остання успішна перевірка о 09:00' in stale


def test_label_is_escaped_and_optional() -> None:
  custom = ScheduleCard('<Дача>', 'Хмельницький', '2.2', 'Europe/Kyiv', DAY, [], None, None)
  assert render_day(custom, at(10)).startswith(
    '📍 <b>&lt;Дача&gt; · Хмельницький · підчерга 2.2</b>'
  )
  unnamed = ScheduleCard(None, 'Хмельницький', '2.2', 'Europe/Kyiv', DAY, [], None, None)
  assert render_day(unnamed, at(10)).startswith('📍 <b>Хмельницький · підчерга 2.2</b>')


def test_render_changes() -> None:
  assert render_changes(TODAY, [Interval(720, 960)]) == (
    'Було: <s>11:00–14:00, 17:00–21:00</s>\nСтало: <b>12:00–16:00</b>'
  )
  assert (
    render_changes([Interval(0, 60)], [])
    == 'Було: <s>00:00–01:00</s>\nСтало: <b>без відключень</b>'
  )
  assert render_changes(None, TODAY) == 'Стало: 11:00–14:00, 17:00–21:00'


@pytest.mark.parametrize(
  ('minutes', 'text'), [(45, '45 хв'), (60, '1 год'), (80, '1 год 20 хв'), (1440, '24 год')]
)
def test_duration(minutes: int, text: str) -> None:
  assert duration(minutes) == text
