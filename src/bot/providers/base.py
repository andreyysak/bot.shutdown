"""Контракт джерела графіків. Кожне джерело (обленерго) реалізує його в окремому модулі."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar, Protocol, runtime_checkable

import httpx

from bot.domain.schedule import DaySchedule


class ProviderError(Exception):
  """Будь-яка помилка джерела. Означає «даних немає», а не «відключень немає»."""


class FetchError(ProviderError):
  """Не вдалося отримати дані: мережа, таймаут, HTTP-помилка."""


class ParseError(ProviderError):
  """Дані отримано, але їх формат не впізнано."""


class ScheduleProvider(ABC):
  """Джерело графіків одного міста.

  fetch() повертає всі графіки, які зараз опубліковані (сьогодні, а часто й завтра).
  Якщо графік не вдалося отримати чи розібрати, fetch() кидає FetchError або ParseError
  і ніколи не повертає порожній список замість помилки.
  """

  key: ClassVar[str]
  # Сторінка джерела, де користувач може дізнатися свою підчергу за адресою
  queue_lookup_url: ClassVar[str | None] = None

  def __init__(self, http: httpx.AsyncClient) -> None:
    self.http = http

  @abstractmethod
  async def fetch(self) -> list[DaySchedule]: ...


@dataclass(frozen=True, slots=True)
class AddressOption:
  id: str
  name: str


@runtime_checkable
class AddressLookup(Protocol):
  """Необов'язкова можливість провайдера: знайти підчерги за адресою.

  Перевірка: isinstance(provider, AddressLookup).
  """

  async def search_settlements(self, term: str) -> list[AddressOption]: ...

  async def search_streets(self, settlement_id: str, term: str) -> list[AddressOption]: ...

  async def list_houses(self, street_id: str) -> list[str]: ...

  async def find_queues(self, street_id: str, house: str) -> list[str]:
    """Коди підчерг («1.1»), до яких належить будинок. Їх може бути кілька."""
    ...
