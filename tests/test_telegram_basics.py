from collections.abc import AsyncIterator

import pytest
from aiogram import Bot, Dispatcher, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.base import StorageKey
from aiogram.methods import SetMyCommands
from aiogram.types import CallbackQuery, Message, ReplyKeyboardMarkup
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from bot.db.models import User
from bot.db.repositories import users
from bot.telegram import texts
from bot.telegram.app import create_dispatcher, set_commands
from bot.telegram.middlewares import ThrottlingMiddleware
from tests.telegram_helpers import (
  FakeSession,
  callback_update,
  make_bot,
  membership_update,
  message_update,
  tg_user,
)

USER_IDS = [900_001, 900_002]


class Demo(StatesGroup):
  waiting = State()


def demo_router() -> Router:
  """Роутер лише для тестів: FSM-стан і handler, що падає."""
  router = Router(name='demo')

  @router.message(F.text == 'почати')
  async def begin(message: Message, state: FSMContext) -> None:
    await state.set_state(Demo.waiting)
    await message.answer('чекаю')

  @router.message(F.text == 'зламати')
  async def boom(message: Message, session: AsyncSession) -> None:
    await users.set_bot_blocked(session, message.chat.id, True)
    raise RuntimeError('помилка в handler')

  @router.callback_query(F.data == 'зламати')
  async def boom_callback(query: CallbackQuery) -> None:
    raise RuntimeError('помилка в handler')

  return router


@pytest.fixture
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
  return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def setup(
  session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[tuple[Dispatcher, Bot, FakeSession]]:
  dispatcher = create_dispatcher(session_factory, throttle_rate=0, routers=[demo_router()])
  bot, fake = make_bot()
  yield dispatcher, bot, fake
  async with session_factory() as session, session.begin():
    await session.execute(delete(User).where(User.telegram_id.in_(USER_IDS)))


async def load_user(factory: async_sessionmaker[AsyncSession], telegram_id: int) -> User | None:
  async with factory() as session:
    return await users.get_user(session, telegram_id)


async def test_start_twice_creates_one_user(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  user = tg_user(USER_IDS[0], first_name='<Андрій>')

  await dispatcher.feed_update(bot, message_update(user, '/start'))
  await dispatcher.feed_update(bot, message_update(user, '/start'))

  async with session_factory() as session:
    count = await session.scalar(
      select(func.count()).select_from(User).where(User.telegram_id == user.id)
    )
  assert count == 1
  # Без локацій після вітання одразу йде вибір міста
  first, choose_city, second, _ = fake.sent()
  assert choose_city.text == texts.CHOOSE_CITY
  assert second.text == first.text
  assert first.text.startswith('Вітаю, &lt;Андрій&gt;!')
  assert isinstance(first.reply_markup, ReplyKeyboardMarkup)
  buttons = [button.text for row in first.reply_markup.keyboard for button in row]
  assert buttons == [texts.BUTTON_MY_SCHEDULE, texts.BUTTON_MY_LOCATIONS, texts.BUTTON_SETTINGS]


async def test_help_and_unknown_text(setup: tuple[Dispatcher, Bot, FakeSession]) -> None:
  dispatcher, bot, fake = setup
  user = tg_user(USER_IDS[0])

  await dispatcher.feed_update(bot, message_update(user, '/help'))
  await dispatcher.feed_update(bot, message_update(user, 'привіт'))
  await dispatcher.feed_update(bot, message_update(user, texts.BUTTON_SETTINGS))

  assert [m.text for m in fake.sent()] == [texts.HELP, texts.UNKNOWN_INPUT, texts.COMING_SOON]


async def test_cancel_clears_any_state(setup: tuple[Dispatcher, Bot, FakeSession]) -> None:
  dispatcher, bot, fake = setup
  user = tg_user(USER_IDS[0])
  key = StorageKey(bot_id=bot.id, chat_id=user.id, user_id=user.id)

  await dispatcher.feed_update(bot, message_update(user, 'почати'))
  assert await dispatcher.storage.get_state(key) == Demo.waiting.state

  # У стані діалогу fallback не відповідає на довільний текст
  await dispatcher.feed_update(bot, message_update(user, 'щось'))
  await dispatcher.feed_update(bot, message_update(user, texts.BUTTON_CANCEL))
  assert await dispatcher.storage.get_state(key) is None

  await dispatcher.feed_update(bot, message_update(user, '/cancel'))
  assert [m.text for m in fake.sent()] == ['чекаю', texts.CANCELLED, texts.NOTHING_TO_CANCEL]


async def test_start_resets_state(setup: tuple[Dispatcher, Bot, FakeSession]) -> None:
  dispatcher, bot, _ = setup
  user = tg_user(USER_IDS[0])
  key = StorageKey(bot_id=bot.id, chat_id=user.id, user_id=user.id)

  await dispatcher.feed_update(bot, message_update(user, 'почати'))
  await dispatcher.feed_update(bot, message_update(user, '/start'))

  assert await dispatcher.storage.get_state(key) is None


async def test_block_and_unblock(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  user = tg_user(USER_IDS[0])
  await dispatcher.feed_update(bot, message_update(user, '/start'))

  await dispatcher.feed_update(bot, membership_update(user, blocked=True))
  stored = await load_user(session_factory, user.id)
  assert stored is not None and stored.is_bot_blocked

  await dispatcher.feed_update(bot, membership_update(user, blocked=False))
  stored = await load_user(session_factory, user.id)
  assert stored is not None and not stored.is_bot_blocked
  assert len(fake.sent()) == 2  # лише відповіді на /start


async def test_writing_to_bot_unblocks_user(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, _ = setup
  user = tg_user(USER_IDS[0])
  await dispatcher.feed_update(bot, message_update(user, '/start'))
  await dispatcher.feed_update(bot, membership_update(user, blocked=True))

  await dispatcher.feed_update(bot, message_update(user, '/help'))

  stored = await load_user(session_factory, user.id)
  assert stored is not None and not stored.is_bot_blocked


async def test_handler_error_rolls_back_and_informs_user(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  user = tg_user(USER_IDS[1])

  await dispatcher.feed_update(bot, message_update(user, 'зламати'))
  await dispatcher.feed_update(bot, callback_update(user, 'зламати'))

  assert [m.text for m in fake.sent()] == [texts.ERROR]
  assert [(a.text, a.show_alert) for a in fake.answers()] == [(texts.ERROR, True)]
  # Транзакцію відкочено разом з upsert, тож користувача немає
  assert await load_user(session_factory, user.id) is None


async def test_throttling_drops_too_frequent_updates() -> None:
  now = 100.0
  throttling = ThrottlingMiddleware(rate=0.5, clock=lambda: now)
  user = tg_user(USER_IDS[0])
  handled: list[str] = []

  async def handler(event: object, data: dict[str, object]) -> None:
    handled.append('ok')

  bot, fake = make_bot()
  message = message_update(user, 'a').message
  assert message is not None
  await throttling(handler, message, {'event_from_user': user})
  await throttling(handler, message, {'event_from_user': user})
  query = callback_update(user, 'x').callback_query
  assert query is not None
  await throttling(handler, query.as_(bot), {'event_from_user': user})
  now += 1
  await throttling(handler, message, {'event_from_user': user})

  assert handled == ['ok', 'ok']
  assert [a.text for a in fake.answers()] == [texts.TOO_MANY_REQUESTS]


async def test_bot_commands_menu() -> None:
  bot, fake = make_bot()
  await set_commands(bot)

  [request] = fake.requests
  assert isinstance(request, SetMyCommands)
  assert [c.command for c in request.commands] == [
    'start',
    'schedule',
    'locations',
    'help',
    'cancel',
  ]
