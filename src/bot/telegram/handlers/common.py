from aiogram import F, Router
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import User
from bot.db.repositories import subscriptions
from bot.telegram import keyboards, texts
from bot.telegram.handlers import locations


async def start(message: Message, state: FSMContext, user: User, session: AsyncSession) -> None:
  await state.clear()
  await message.answer(texts.welcome(user.first_name), reply_markup=keyboards.main_menu())
  # Новий користувач одразу переходить до вибору міста
  if await subscriptions.count_user_subscriptions(session, user.id) == 0:
    await locations.show_cities(message, session, user, state)


async def help_(message: Message) -> None:
  await message.answer(texts.HELP, reply_markup=keyboards.main_menu())


async def cancel(message: Message, state: FSMContext) -> None:
  had_state = await state.get_state() is not None
  await state.clear()
  await message.answer(
    texts.CANCELLED if had_state else texts.NOTHING_TO_CANCEL, reply_markup=keyboards.main_menu()
  )


async def coming_soon(message: Message, state: FSMContext) -> None:
  await state.clear()
  await message.answer(texts.COMING_SOON, reply_markup=keyboards.main_menu())


async def unknown(message: Message) -> None:
  await message.answer(texts.UNKNOWN_INPUT, reply_markup=keyboards.main_menu())


def create_router() -> Router:
  router = Router(name='common')
  # /start і /cancel працюють з будь-якого стану діалогу
  router.message.register(start, CommandStart())
  router.message.register(help_, Command('help'))
  router.message.register(cancel, Command('cancel'))
  router.message.register(cancel, F.text == texts.BUTTON_CANCEL)
  return router


def create_fallback_router() -> Router:
  """Підключається останнім: заглушки ще не реалізованих розділів і відповідь на решту."""
  router = Router(name='fallback')
  # Кнопки меню працюють з будь-якого стану й скидають його
  for trigger in (
    Command('schedule'),
    F.text == texts.BUTTON_MY_SCHEDULE,
    F.text == texts.BUTTON_SETTINGS,
  ):
    router.message.register(coming_soon, trigger)
  router.message.register(unknown, StateFilter(None))
  return router
