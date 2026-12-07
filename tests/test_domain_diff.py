import datetime as dt

from bot.domain.diff import QueueDiff, content_hash, diff_queue, diff_schedules
from bot.domain.schedule import DaySchedule, Interval

DAY = dt.date(2026, 12, 7)


def schedule(queues: dict[str, list[Interval]], url: str = 'a', raw: str = 'a') -> DaySchedule:
  return DaySchedule(DAY, queues, url, raw)


def test_hash_ignores_source_raw_text_and_order() -> None:
  first = schedule({'1.1': [Interval(0, 60), Interval(600, 720)], '1.2': []})
  second = schedule({'1.2': [], '1.1': [Interval(600, 720), Interval(0, 60)]}, 'b', 'інший')
  assert content_hash(first) == content_hash(second)
  assert len(content_hash(first)) == 64


def test_hash_depends_on_date_and_intervals() -> None:
  base = schedule({'1.1': [Interval(0, 60)]})
  assert content_hash(base) != content_hash(schedule({'1.1': [Interval(0, 90)]}))
  assert content_hash(base) != content_hash(schedule({'1.1': [Interval(0, 60)], '1.2': []}))
  other_day = DaySchedule(dt.date(2026, 12, 8), base.queues, 'a', 'a')
  assert content_hash(base) != content_hash(other_day)


def test_diff_added_removed_shifted() -> None:
  old = [Interval(360, 480), Interval(720, 960), Interval(1260, 1440)]
  new = [Interval(360, 480), Interval(780, 1020), Interval(1080, 1140)]

  assert diff_queue('3.1', old, new) == QueueDiff(
    code='3.1',
    added=[Interval(1080, 1140)],
    removed=[Interval(1260, 1440)],
    shifted=[(Interval(720, 960), Interval(780, 1020))],
  )


def test_diff_only_changed_queues() -> None:
  old = {'1.1': [Interval(0, 60)], '3.1': [Interval(600, 720)]}
  new = {'1.1': [Interval(0, 60)], '3.1': [Interval(600, 780)]}

  changes = diff_schedules(old, new)
  assert list(changes) == ['3.1']
  assert changes['3.1'].shifted == [(Interval(600, 720), Interval(600, 780))]


def test_diff_against_nothing_and_missing_queue() -> None:
  assert list(diff_schedules(None, {'1.1': [Interval(0, 60)], '1.2': []})) == ['1.1']
  # Підчергу, яку джерело не описало, не вважаємо зміненою
  assert diff_schedules({'1.1': [Interval(0, 60)]}, {}) == {}
