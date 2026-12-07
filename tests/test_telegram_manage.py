import datetime as dt
from collections.abc import AsyncIterator

import pytest
from aiogram import Bot, Dispatcher
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardRemove
from aiogram.types import User as TelegramUser
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from bot.db.models import Queue, Subscription, User
from bot.db.repositories import subscriptions, users
from bot.domain.quiet import is_quiet_time
from bot.telegram import texts
from bot.telegram.app import create_dispatcher
from tests.telegram_helpers import FakeSession, callback_update, make_bot, message_update, tg_user

USER = tg_user(920_001)
STRANGER = tg_user(920_002)


@pytest.fixture
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
  return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def setup(
  session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[tuple[Dispatcher, Bot, FakeSession]]:
  bot, fake = make_bot()
  yield create_dispatcher(session_factory, throttle_rate=0), bot, fake
  async with session_factory() as session, session.begin():
    await session.execute(delete(User).where(User.telegram_id.in_([USER.id, STRANGER.id])))


async def add_locations(
  factory: async_sessionmaker[AsyncSession], telegram_id: int, codes: list[str]
) -> list[int]:
  async with factory() as session, session.begin():
    user = await users.upsert_user(session, telegram_id, None, 'Тест')
    ids = []
    for index, code in enumerate(codes):
      queue = await session.scalar(select(Queue).where(Queue.code == code))
      assert queue is not None
      item = await subscriptions.add_subscription(session, user.id, queue.id, f'Локація {index}')
      ids.append(item.id)
    return ids


async def load(factory: async_sessionmaker[AsyncSession], sub_id: int) -> Subscription | None:
  async with factory() as session:
    return await session.scalar(
      select(Subscription)
      .where(Subscription.id == sub_id)
      .execution_options(populate_existing=True)
    )


def last(fake: FakeSession) -> SendMessage | EditMessageText:
  for request in reversed(fake.requests):
    if isinstance(request, SendMessage | EditMessageText):
      return request
  raise AssertionError('Немає повідомлень')


def press(fake: FakeSession, text: str) -> str:
  markup = last(fake).reply_markup
  assert isinstance(markup, InlineKeyboardMarkup)
  for row in markup.inline_keyboard:
    for item in row:
      if item.text == text:
        assert item.callback_data is not None
        return item.callback_data
  raise AssertionError(f'Немає кнопки {text!r}')


async def click(
  setup: tuple[Dispatcher, Bot, FakeSession], text: str, user: TelegramUser = USER
) -> None:
  dispatcher, bot, fake = setup
  await dispatcher.feed_update(bot, callback_update(user, press(fake, text)))


async def send(setup: tuple[Dispatcher, Bot, FakeSession], text: str) -> None:
  dispatcher, bot, _ = setup
  await dispatcher.feed_update(bot, message_update(USER, text))


async def open_card(setup: tuple[Dispatcher, Bot, FakeSession], button: str) -> None:
  await send(setup, texts.BUTTON_MY_LOCATIONS)
  await click(setup, button)


async def test_toggle_notifications_affects_mailing(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  [sub_id] = await add_locations(session_factory, USER.id, ['2.1'])
  item = await load(session_factory, sub_id)
  assert item is not None

  await open_card(setup, '📍 Локація 0 · 2.1')
  assert '🔔 Сповіщення про зміни графіка: увімкнено' in last(setup[2]).text
  await click(setup, texts.button_notify(True))

  assert '🔔 Сповіщення про зміни графіка: вимкнено' in last(setup[2]).text
  async with session_factory() as session:
    receivers = await subscriptions.list_change_subscribers(session, [item.queue_id])
  assert sub_id not in [s.id for s in receivers]

  await click(setup, texts.button_notify(False))
  async with session_factory() as session:
    receivers = await subscriptions.list_change_subscribers(session, [item.queue_id])
  assert sub_id in [s.id for s in receivers]


async def test_reminder_cycles_through_options(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  [sub_id] = await add_locations(session_factory, USER.id, ['1.1'])
  await open_card(setup, '📍 Локація 0 · 1.1')

  seen = []
  current: int | None = None
  for _ in range(4):
    await click(setup, texts.button_reminder(current))
    item = await load(session_factory, sub_id)
    assert item is not None
    current = item.remind_minutes
    seen.append(current)
  assert seen == [15, 30, 60, None]


async def test_rename(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  [sub_id] = await add_locations(session_factory, USER.id, ['1.1'])
  await open_card(setup, '📍 Локація 0 · 1.1')
  await click(setup, texts.BUTTON_RENAME)
  assert last(setup[2]).text == texts.RENAME_PROMPT

  await send(setup, 'Офіс')

  assert last(setup[2]).text.startswith('📍 <b>Офіс</b>')
  item = await load(session_factory, sub_id)
  assert item is not None and item.label == 'Офіс'


async def test_change_queue(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  first, _ = await add_locations(session_factory, USER.id, ['1.1', '3.2'])
  await open_card(setup, '📍 Локація 0 · 1.1')
  await click(setup, texts.BUTTON_CHANGE_QUEUE)

  # Підчерга іншої локації зайнята
  await click(setup, '3.2')
  assert setup[2].answers()[-1].text == texts.QUEUE_TAKEN

  await click(setup, '4.1')
  assert 'Хмельницький, підчерга 4.1' in last(setup[2]).text
  item = await load(session_factory, first)
  assert item is not None
  async with session_factory() as session:
    queue = await session.get(Queue, item.queue_id)
  assert queue is not None and queue.code == '4.1'


async def test_delete_location_with_confirmation(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  [sub_id] = await add_locations(session_factory, USER.id, ['1.1'])
  await open_card(setup, '📍 Локація 0 · 1.1')

  await click(setup, texts.BUTTON_DELETE)
  await click(setup, texts.BUTTON_KEEP)
  assert await load(session_factory, sub_id) is not None

  await click(setup, texts.BUTTON_DELETE)
  await click(setup, texts.BUTTON_CONFIRM_DELETE)
  assert await load(session_factory, sub_id) is None
  assert last(setup[2]).text == texts.NO_LOCATIONS


async def test_cannot_touch_someone_elses_location(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  [foreign] = await add_locations(session_factory, STRANGER.id, ['1.1'])
  dispatcher, bot, fake = setup

  await dispatcher.feed_update(bot, callback_update(USER, f'loc:delete_ok:{foreign}:0'))

  assert fake.answers()[0].text == texts.LOCATION_NOT_FOUND
  assert await load(session_factory, foreign) is not None


async def test_location_limit(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  await add_locations(session_factory, USER.id, ['1.1', '1.2', '2.1', '2.2', '3.1'])
  await send(setup, texts.BUTTON_MY_LOCATIONS)

  markup = last(setup[2]).reply_markup
  assert isinstance(markup, InlineKeyboardMarkup)
  assert texts.BUTTON_ADD_LOCATION not in [b.text for row in markup.inline_keyboard for b in row]
  dispatcher, bot, fake = setup
  await dispatcher.feed_update(bot, callback_update(USER, 'add_location'))
  assert fake.answers()[-1].text == texts.TOO_MANY_SUBSCRIPTIONS


async def test_quiet_hours_toggle(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  await send(setup, texts.BUTTON_SETTINGS)
  assert 'Тихі години: увімкнено' in last(setup[2]).text

  await click(setup, texts.button_quiet_hours(True))

  assert 'Тихі години: вимкнено' in last(setup[2]).text
  async with session_factory() as session:
    user = await users.get_user(session, USER.id)
  assert user is not None and user.quiet_hours is False


async def test_delete_me(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  await add_locations(session_factory, USER.id, ['1.1'])
  await send(setup, '/delete_me')
  await click(setup, texts.BUTTON_KEEP)
  assert last(setup[2]).text == texts.DELETE_CANCELLED

  await send(setup, '/delete_me')
  await click(setup, texts.BUTTON_CONFIRM_DELETE_ME)

  final = last(setup[2])
  assert final.text == texts.DATA_DELETED
  assert isinstance(final.reply_markup, ReplyKeyboardRemove)
  async with session_factory() as session:
    assert await users.get_user(session, USER.id) is None


@pytest.mark.parametrize(
  ('time', 'quiet'),
  [(dt.time(22, 59), False), (dt.time(23, 0), True), (dt.time(3, 0), True), (dt.time(7, 0), False)],
)
def test_quiet_time(time: dt.time, quiet: bool) -> None:
  assert is_quiet_time(time) is quiet
