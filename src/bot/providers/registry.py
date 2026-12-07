"""Реєстр провайдерів: cities.provider_key -> клас провайдера.

Ядро звертається до провайдерів лише через цей модуль. Конкретні провайдери лежать
у пакеті bot.providers і реєструються декоратором @register; модулі пакета
імпортуються автоматично, тож для нового міста не треба змінювати ядро.
"""

import importlib
import pkgutil

import httpx

from bot.providers.base import ScheduleProvider

_SERVICE_MODULES = {'base', 'registry'}

_providers: dict[str, type[ScheduleProvider]] = {}
_discovered = False


class UnknownProviderError(LookupError):
  pass


def register[P: type[ScheduleProvider]](provider: P) -> P:
  key = getattr(provider, 'key', None)
  if not key:
    raise TypeError(f'{provider.__name__} не має атрибута key')
  existing = _providers.get(key)
  if existing is not None and existing is not provider:
    raise ValueError(f'Провайдер з ключем {key!r} вже зареєстровано: {existing.__name__}')
  _providers[key] = provider
  return provider


def unregister(key: str) -> None:
  _providers.pop(key, None)


def _discover() -> None:
  global _discovered
  if _discovered:
    return
  package = importlib.import_module('bot.providers')
  for module in pkgutil.iter_modules(package.__path__):
    if module.name not in _SERVICE_MODULES and not module.name.startswith('_'):
      importlib.import_module(f'bot.providers.{module.name}')
  _discovered = True


def available_keys() -> list[str]:
  _discover()
  return sorted(_providers)


def get_provider_class(key: str) -> type[ScheduleProvider]:
  _discover()
  try:
    return _providers[key]
  except KeyError:
    raise UnknownProviderError(f'Невідомий провайдер {key!r}') from None


def create_provider(key: str, http: httpx.AsyncClient) -> ScheduleProvider:
  return get_provider_class(key)(http)
