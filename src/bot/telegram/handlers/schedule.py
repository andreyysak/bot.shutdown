"""Екран «Мій графік». Дані лише з бази: натискання не звертається до сайту обленерго."""

import datetime as dt

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import Subscription, User
from bot.db.repositories import subscriptions
from bot.services.views import build_card, city_today
from bot.telegram import keyboards, texts
from bot.telegram.keyboards import ScheduleCallback
from bot.telegram.schedule_view import render_day


async def _render(
  session: AsyncSession, item: Subscription, items: list[Subscription], day: int
) -> tuple[str, InlineKeyboardMarkup]:
  now = dt.datetime.now(dt.UTC)
  city = item.queue.city
  date = city_today(city, now) + dt.timedelta(days=day)
  card = await build_card(session, city, item.queue_id, item.queue.code, item.label, date)
  return render_day(card, now), keyboards.schedule(item, items, day)


async def my_schedule(
  message: Message, session: AsyncSession, user: User, state: FSMContext
) -> None:
  await state.clear()
  items = await subscriptions.list_user_subscriptions(session, user.id)
  if not items:
    await message.answer(texts.NO_LOCATIONS, reply_markup=keyboards.locations([], can_add=True))
    return
  text, markup = await _render(session, items[0], items, 0)
  await message.answer(text, reply_markup=markup)


async def on_schedule(
  query: CallbackQuery, callback_data: ScheduleCallback, session: AsyncSession, user: User
) -> None:
  items = await subscriptions.list_user_subscriptions(session, user.id)
  item = next((i for i in items if i.id == callback_data.sub_id), None)
  if item is None:
    await query.answer(texts.LOCATION_NOT_FOUND, show_alert=True)
    return

  text, markup = await _render(session, item, items, 1 if callback_data.day == 1 else 0)
  if not isinstance(query.message, Message):
    await query.answer()
    if query.bot is not None:
      await query.bot.send_message(query.from_user.id, text, reply_markup=markup)
    return
  try:
    await query.message.edit_text(text, reply_markup=markup)
  except TelegramBadRequest as error:
    # Telegram відхиляє редагування без змін: для користувача це просто «актуально»
    if 'message is not modified' not in error.message:
      raise
    await query.answer(texts.UP_TO_DATE)
    return
  await query.answer()


def create_router() -> Router:
  router = Router(name='schedule')
  router.message.register(my_schedule, F.text == texts.BUTTON_MY_SCHEDULE)
  router.message.register(my_schedule, Command('schedule'))
  router.callback_query.register(on_schedule, ScheduleCallback.filter())
  return router
