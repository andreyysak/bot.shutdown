import pytest

from bot.domain.schedule import Interval, format_minute


def test_interval_text_and_duration() -> None:
  interval = Interval(1020, 1440)
  assert str(interval) == '17:00–24:00'
  assert interval.duration == 420
  assert format_minute(0) == '00:00'


def test_intervals_sort_by_start() -> None:
  assert sorted([Interval(600, 700), Interval(0, 60)]) == [Interval(0, 60), Interval(600, 700)]


@pytest.mark.parametrize(('start', 'end'), [(-1, 10), (60, 60), (120, 60), (0, 1441)])
def test_invalid_interval(start: int, end: int) -> None:
  with pytest.raises(ValueError, match='Некоректний інтервал'):
    Interval(start, end)
