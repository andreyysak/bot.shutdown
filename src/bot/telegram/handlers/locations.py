"""Додавання локації: місто → підчерга → назва → графік на сьогодні."""

import datetime as dt

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import Queue, User
from bot.db.repositories import cities, subscriptions
from bot.providers import registry
from bot.services.views import build_card, city_today
from bot.telegram import keyboards, texts
from bot.telegram.keyboards import BackCallback, CityCallback, LabelCallback, QueueCallback
from bot.telegram.replies import alert, reply
from bot.telegram.schedule_view import render_day


class AddLocation(StatesGroup):
  label = State()


async def show_cities(
  target: Message | CallbackQuery, session: AsyncSession, user: User, state: FSMContext
) -> None:
  await state.clear()
  if await subscriptions.count_user_subscriptions(session, user.id) >= texts.MAX_SUBSCRIPTIONS:
    await alert(target, texts.TOO_MANY_SUBSCRIPTIONS)
    return
  active = await cities.list_active_cities(session)
  if not active:
    await alert(target, texts.NO_CITIES)
    return
  await reply(target, texts.CHOOSE_CITY, keyboards.cities(active))


async def _show_queues(
  target: CallbackQuery, session: AsyncSession, state: FSMContext, city_id: int
) -> None:
  await state.clear()
  city = await cities.get_city(session, city_id)
  if city is None or not city.is_active:
    await target.answer(texts.CITY_UNAVAILABLE, show_alert=True)
    return
  try:
    lookup_url = registry.get_provider_class(city.provider_key).queue_lookup_url
  except registry.UnknownProviderError:
    lookup_url = None
  markup = keyboards.queues(await cities.list_queues(session, city.id), city.id, lookup_url)
  await reply(target, texts.choose_queue(city.name), markup)


async def on_add_location(
  query: CallbackQuery, session: AsyncSession, user: User, state: FSMContext
) -> None:
  await show_cities(query, session, user, state)


async def on_city(
  query: CallbackQuery, callback_data: CityCallback, session: AsyncSession, state: FSMContext
) -> None:
  await _show_queues(query, session, state, callback_data.city_id)


async def _active_queue(session: AsyncSession, queue_id: int) -> Queue | None:
  queue = await cities.get_queue_by_id(session, queue_id)
  if queue is None or not queue.city.is_active:
    return None
  return queue


async def on_queue(
  query: CallbackQuery, callback_data: QueueCallback, session: AsyncSession, state: FSMContext
) -> None:
  queue = await _active_queue(session, callback_data.queue_id)
  if queue is None:
    await query.answer(texts.QUEUE_UNAVAILABLE, show_alert=True)
    return
  await state.set_state(AddLocation.label)
  await state.update_data(queue_id=queue.id)
  await reply(
    query,
    texts.choose_label(queue.city.name, queue.code),
    keyboards.labels(queue.id, queue.city_id),
  )


async def on_back(
  query: CallbackQuery,
  callback_data: BackCallback,
  session: AsyncSession,
  user: User,
  state: FSMContext,
) -> None:
  if callback_data.to == 'queues':
    await _show_queues(query, session, state, callback_data.city_id)
  else:
    await show_cities(query, session, user, state)


async def _save(
  target: Message | CallbackQuery,
  session: AsyncSession,
  user: User,
  state: FSMContext,
  queue_id: int,
  label: str,
) -> None:
  await state.clear()
  queue = await _active_queue(session, queue_id)
  if queue is None:
    await alert(target, texts.QUEUE_UNAVAILABLE)
    return

  existing = await subscriptions.find_subscription(session, user.id, queue.id)
  if existing is not None:
    header = texts.location_exists(existing.label, queue.code)
    label = existing.label or label
  elif await subscriptions.count_user_subscriptions(session, user.id) >= texts.MAX_SUBSCRIPTIONS:
    header = texts.TOO_MANY_SUBSCRIPTIONS
  else:
    await subscriptions.add_subscription(session, user.id, queue.id, label=label)
    header = texts.location_added(label, queue.code)

  now = dt.datetime.now(dt.UTC)
  card = await build_card(
    session, queue.city, queue.id, queue.code, label, city_today(queue.city, now)
  )
  await reply(target, f'{header}\n\n{render_day(card, now)}')


async def on_label_button(
  query: CallbackQuery,
  callback_data: LabelCallback,
  session: AsyncSession,
  user: User,
  state: FSMContext,
) -> None:
  label = texts.LABELS.get(callback_data.label, texts.LABELS['home'])
  await _save(query, session, user, state, callback_data.queue_id, label)


async def on_label_text(
  message: Message, session: AsyncSession, user: User, state: FSMContext
) -> None:
  label = ' '.join((message.text or '').split())
  if len(label) > texts.MAX_LABEL_LENGTH:
    await message.answer(texts.LABEL_TOO_LONG)
    return
  queue_id = (await state.get_data()).get('queue_id')
  if queue_id is None:
    await state.clear()
    await message.answer(texts.UNKNOWN_INPUT, reply_markup=keyboards.main_menu())
    return
  await _save(message, session, user, state, int(queue_id), label)


async def on_label_other(message: Message) -> None:
  await message.answer(texts.LABEL_EXPECTED)


def create_router() -> Router:
  router = Router(name='locations')
  router.callback_query.register(on_add_location, F.data == keyboards.ADD_LOCATION)
  router.callback_query.register(on_city, CityCallback.filter())
  router.callback_query.register(on_queue, QueueCallback.filter())
  router.callback_query.register(on_back, BackCallback.filter())
  router.callback_query.register(on_label_button, LabelCallback.filter())
  # Текст, що не збігається з кнопками меню, у стані вибору назви вважаємо назвою
  router.message.register(
    on_label_text,
    StateFilter(AddLocation.label),
    F.text,
    ~F.text.startswith('/'),
    ~F.text.in_({texts.BUTTON_MY_SCHEDULE, texts.BUTTON_SETTINGS, texts.BUTTON_CANCEL}),
  )
  router.message.register(on_label_other, StateFilter(AddLocation.label), ~F.text)
  return router
