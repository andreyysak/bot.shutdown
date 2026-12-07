"""Періодичне оновлення графіків усіх активних міст і алерти адміну."""

import asyncio
import datetime as dt
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bot.db.base import utcnow
from bot.db.models import FetchStatus
from bot.db.repositories import cities, schedules
from bot.providers.base import ParseError
from bot.providers.registry import create_provider
from bot.services.schedules import ScheduleChanged, UnknownQueueError, store_schedules

logger = logging.getLogger(__name__)

FETCH_LOG_RETENTION = dt.timedelta(days=30)
MAX_ERROR_LENGTH = 2000

# Обробник подій змін. Викликається в тій самій транзакції, що й збереження версії,
# тож події не губляться і не дублюються після рестарту.
EventHandler = Callable[[AsyncSession, list[ScheduleChanged]], Awaitable[object]]


class AdminNotifier(Protocol):
  """Канал алертів адміну. Реалізація для Telegram: bot.telegram.admin."""

  async def notify(self, text: str) -> None: ...


@dataclass(frozen=True, slots=True)
class CityRef:
  id: int
  name: str
  provider_key: str


@dataclass
class _CityState:
  failures: int = 0
  alerted: bool = False


# Помилки даних: повтор через хвилину їх не виправить, адміну треба знати одразу
_DATA_ERRORS = (ParseError, UnknownQueueError)


class ScheduleRefresher:
  def __init__(
    self,
    session_factory: async_sessionmaker[AsyncSession],
    http: httpx.AsyncClient,
    notifier: AdminNotifier,
    *,
    interval: float,
    alert_after_failures: int = 3,
    jitter: float = 0.1,
    retry_base: float = 60,
    retry_max: float = 1800,
    on_events: EventHandler | None = None,
    clock: Callable[[], dt.datetime] = utcnow,
  ) -> None:
    self.session_factory = session_factory
    self.http = http
    self.notifier = notifier
    self.interval = interval
    self.alert_after_failures = alert_after_failures
    self.jitter = jitter
    self.retry_base = retry_base
    self.retry_max = retry_max
    self.on_events = on_events
    self.clock = clock
    self._states: dict[int, _CityState] = {}
    self._locks: dict[int, asyncio.Lock] = {}

  def _state(self, city_id: int) -> _CityState:
    return self._states.setdefault(city_id, _CityState())

  def next_delay(self, city_id: int) -> float:
    """Пауза до наступної перевірки: звичайний інтервал або зростаюча пауза після збоїв."""
    failures = self._state(city_id).failures
    if failures:
      return float(min(self.retry_base * 2 ** (failures - 1), self.retry_max))
    spread = self.interval * self.jitter
    return max(0.0, self.interval + random.uniform(-spread, spread))

  async def refresh_city(self, city: CityRef) -> list[ScheduleChanged]:
    """Один цикл оновлення міста. Не кидає винятків: помилки логуються та рахуються."""
    lock = self._locks.setdefault(city.id, asyncio.Lock())
    async with lock:
      started = self.clock()
      try:
        events = await self._fetch_and_store(city, started)
      except Exception as error:
        await self._handle_failure(city, started, error)
        return []
      await self._handle_success(city)
      return events

  async def _fetch_and_store(self, city: CityRef, started: dt.datetime) -> list[ScheduleChanged]:
    days = await create_provider(city.provider_key, self.http).fetch()
    if not days:
      raise ParseError('Провайдер повернув порожній результат')

    async with self.session_factory() as session, session.begin():
      events = await store_schedules(session, city.id, days, started)
      status = FetchStatus.OK if events else FetchStatus.UNCHANGED
      await schedules.add_fetch_log(session, city.id, started, status)
      await schedules.delete_fetch_log_before(session, city.id, started - FETCH_LOG_RETENTION)
      if events and self.on_events is not None:
        await self.on_events(session, events)

    logger.info(
      'Графік %s перевірено: %s',
      city.name,
      ', '.join(f'{e.date} v{e.version}' for e in events) or 'без змін',
    )
    return events

  async def _handle_failure(self, city: CityRef, started: dt.datetime, error: Exception) -> None:
    state = self._state(city.id)
    state.failures += 1
    message = f'{type(error).__name__}: {error}'
    is_data_error = isinstance(error, _DATA_ERRORS)

    if is_data_error or isinstance(error, httpx.HTTPError | OSError):
      logger.warning('Не вдалося оновити графік %s (%s): %s', city.name, state.failures, message)
    else:
      logger.exception('Неочікувана помилка оновлення графіка %s', city.name)

    try:
      async with self.session_factory() as session, session.begin():
        await schedules.add_fetch_log(
          session, city.id, started, FetchStatus.ERROR, message[:MAX_ERROR_LENGTH]
        )
    except Exception:
      logger.exception('Не вдалося записати fetch_log для %s', city.name)

    if state.alerted or not (is_data_error or state.failures >= self.alert_after_failures):
      return
    state.alerted = True
    if is_data_error:
      text = (
        f'⚠️ {city.name}: не вдалося розібрати графік. Можливо, змінився формат сторінки '
        f'або графік опубліковано картинкою.\n\n{message}'
      )
    else:
      text = f'⚠️ {city.name}: не вдалося оновити графік {state.failures} рази поспіль.\n\n{message}'
    await self._notify(text + '\n\nКористувачі бачать останній відомий графік.')

  async def _handle_success(self, city: CityRef) -> None:
    state = self._state(city.id)
    was_alerted = state.alerted
    self._states[city.id] = _CityState()
    if was_alerted:
      await self._notify(f'✅ {city.name}: графік знову оновлюється.')

  async def _notify(self, text: str) -> None:
    try:
      await self.notifier.notify(text)
    except Exception:
      logger.exception('Не вдалося надіслати алерт адміну')

  async def run_city(self, city: CityRef, stop: asyncio.Event) -> None:
    while not stop.is_set():
      await self.refresh_city(city)
      try:
        await asyncio.wait_for(stop.wait(), timeout=self.next_delay(city.id))
      except TimeoutError:
        pass

  async def run(self, stop: asyncio.Event) -> None:
    """Оновлює всі активні міста, доки не встановлено stop."""
    async with self.session_factory() as session:
      active = [
        CityRef(city.id, city.name, city.provider_key)
        for city in await cities.list_active_cities(session)
      ]
    if not active:
      logger.warning('Немає активних міст для оновлення графіків')
      return
    logger.info('Оновлення графіків запущено: %s', ', '.join(c.name for c in active))
    async with asyncio.TaskGroup() as group:
      for city in active:
        group.create_task(self.run_city(city, stop), name=f'refresh-{city.id}')
