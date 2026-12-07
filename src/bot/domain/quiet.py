"""Тихі години: у цей час повідомлення надсилаються без звуку."""

import datetime as dt

QUIET_START = dt.time(23, 0)
QUIET_END = dt.time(7, 0)


def is_quiet_time(local: dt.time) -> bool:
  """local: час у часовому поясі міста користувача."""
  return local >= QUIET_START or local < QUIET_END
