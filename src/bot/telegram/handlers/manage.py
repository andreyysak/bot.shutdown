"""Мої локації та налаштування: зміна, видалення локацій, тихі години, видалення даних."""

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import Subscription, User
from bot.db.repositories import cities, subscriptions, users
from bot.telegram import keyboards, texts
from bot.telegram.keyboards import LocationCallback, SettingsCallback
from bot.telegram.replies import alert, reply


class RenameLocation(StatesGroup):
  label = State()


def _next_reminder(current: int | None) -> int | None:
  options = texts.REMINDER_OPTIONS
  index = options.index(current) if current in options else 0
  return options[(index + 1) % len(options)]


# Список локацій


async def _show_list(target: Message | CallbackQuery, session: AsyncSession, user: User) -> None:
  items = await subscriptions.list_user_subscriptions(session, user.id)
  can_add = len(items) < texts.MAX_SUBSCRIPTIONS
  if not items:
    await reply(target, texts.NO_LOCATIONS, keyboards.locations([], can_add=True))
    return
  text = texts.locations_list([(s.label, s.queue.city.name, s.queue.code) for s in items])
  await reply(target, text, keyboards.locations(items, can_add))


async def my_locations(
  message: Message, session: AsyncSession, user: User, state: FSMContext
) -> None:
  await state.clear()
  await _show_list(message, session, user)


# Картка локації


async def _show_card(target: Message | CallbackQuery, item: Subscription) -> None:
  text = texts.location_card(
    item.label, item.queue.city.name, item.queue.code, item.notify_changes, item.remind_minutes
  )
  await reply(target, text, keyboards.location_card(item))


async def on_location(
  query: CallbackQuery,
  callback_data: LocationCallback,
  session: AsyncSession,
  user: User,
  state: FSMContext,
) -> None:
  await state.clear()
  action = callback_data.action
  if action == 'list':
    await _show_list(query, session, user)
    return

  item = await subscriptions.get_user_subscription(session, user.id, callback_data.sub_id)
  if item is None:
    await alert(query, texts.LOCATION_NOT_FOUND)
    await _show_list(query, session, user)
    return

  if action == 'notify':
    item.notify_changes = not item.notify_changes
  elif action == 'remind':
    item.remind_minutes = _next_reminder(item.remind_minutes)
  elif action == 'rename':
    await state.set_state(RenameLocation.label)
    await state.update_data(sub_id=item.id)
    await reply(query, texts.RENAME_PROMPT, keyboards.location_card(item))
    return
  elif action == 'queue':
    queues = await cities.list_queues(session, item.queue.city_id)
    await reply(
      query,
      texts.choose_new_queue(item.label, item.queue.code),
      keyboards.change_queue(item, queues),
    )
    return
  elif action == 'setq':
    changed = await _change_queue(query, session, item, callback_data.value)
    if changed is None:
      return
    item = changed
  elif action == 'delete':
    await reply(
      query, texts.confirm_delete_location(item.label), keyboards.confirm_delete_location(item)
    )
    return
  elif action == 'delete_ok':
    label = item.label
    await subscriptions.delete_subscription(session, user.id, item.id)
    await query.answer(texts.location_deleted(label))
    await _show_list(query, session, user)
    return

  await session.flush()
  await _show_card(query, item)


async def _change_queue(
  query: CallbackQuery, session: AsyncSession, item: Subscription, queue_id: int
) -> Subscription | None:
  """Переносить локацію на іншу підчергу того ж міста; None, якщо це неможливо."""
  queue = await cities.get_queue_by_id(session, queue_id)
  if queue is None or queue.city_id != item.queue.city_id:
    await alert(query, texts.QUEUE_UNAVAILABLE)
    return None
  if await subscriptions.find_subscription(session, item.user_id, queue.id) is not None:
    await alert(query, texts.QUEUE_TAKEN)
    return None
  item.queue_id = queue.id
  await session.flush()
  session.expire(item, ['queue'])
  return await subscriptions.get_user_subscription(session, item.user_id, item.id)


async def on_rename_text(
  message: Message, session: AsyncSession, user: User, state: FSMContext
) -> None:
  label = ' '.join((message.text or '').split())
  if len(label) > texts.MAX_LABEL_LENGTH:
    await message.answer(texts.LABEL_TOO_LONG)
    return
  sub_id = (await state.get_data()).get('sub_id')
  await state.clear()
  item = (
    await subscriptions.get_user_subscription(session, user.id, int(sub_id)) if sub_id else None
  )
  if item is None:
    await message.answer(texts.LOCATION_NOT_FOUND, reply_markup=keyboards.main_menu())
    return
  item.label = label
  await session.flush()
  await _show_card(message, item)


# Налаштування та видалення даних


async def settings(message: Message, user: User, state: FSMContext) -> None:
  await state.clear()
  await message.answer(
    texts.settings(user.quiet_hours), reply_markup=keyboards.settings(user.quiet_hours)
  )


async def delete_me(message: Message, state: FSMContext) -> None:
  await state.clear()
  await message.answer(texts.CONFIRM_DELETE_ME, reply_markup=keyboards.confirm_delete_me())


async def on_settings(
  query: CallbackQuery,
  callback_data: SettingsCallback,
  session: AsyncSession,
  user: User,
  state: FSMContext,
) -> None:
  await state.clear()
  action = callback_data.action
  if action == 'quiet':
    user.quiet_hours = not user.quiet_hours
    await session.flush()
    await reply(query, texts.settings(user.quiet_hours), keyboards.settings(user.quiet_hours))
  elif action == 'delete_me':
    await reply(query, texts.CONFIRM_DELETE_ME, keyboards.confirm_delete_me())
  elif action == 'delete_me_ok':
    await users.delete_user(session, user.telegram_id)
    await reply(query, texts.DATA_DELETED_SHORT)
    if query.bot is not None:
      await query.bot.send_message(
        user.telegram_id, texts.DATA_DELETED, reply_markup=ReplyKeyboardRemove()
      )
  else:
    await reply(query, texts.DELETE_CANCELLED)


def create_router() -> Router:
  router = Router(name='manage')
  router.message.register(my_locations, F.text == texts.BUTTON_MY_LOCATIONS)
  router.message.register(my_locations, Command('locations'))
  router.message.register(settings, F.text == texts.BUTTON_SETTINGS)
  router.message.register(settings, Command('settings'))
  router.message.register(delete_me, Command('delete_me'))
  router.callback_query.register(on_location, LocationCallback.filter())
  router.callback_query.register(on_settings, SettingsCallback.filter())
  router.message.register(
    on_rename_text,
    StateFilter(RenameLocation.label),
    F.text,
    ~F.text.startswith('/'),
    ~F.text.in_(texts.MENU_BUTTONS),
  )
  return router
