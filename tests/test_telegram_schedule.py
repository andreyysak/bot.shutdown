import datetime as dt
import time
from collections.abc import AsyncIterator

import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from bot.db.models import City, Queue, Schedule, User
from bot.db.repositories import schedules, subscriptions, users
from bot.db.repositories.schedules import IntervalRow
from bot.services.views import city_today
from bot.telegram import texts
from bot.telegram.app import create_dispatcher
from tests.telegram_helpers import FakeSession, callback_update, make_bot, message_update, tg_user

USER = tg_user(930_001)
STRANGER = tg_user(930_002)
TEST_SOURCE = 'test://schedule-screen'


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
    await session.execute(delete(Schedule).where(Schedule.source_url == TEST_SOURCE))


async def prepare(
  factory: async_sessionmaker[AsyncSession], telegram_id: int = USER.id
) -> list[int]:
  """Дві локації (1.1 «Дім», 4.2 «Робота») і графік на сьогодні для 1.1."""
  async with factory() as session, session.begin():
    city = await session.scalar(select(City).where(City.slug == 'khmelnytskyi'))
    assert city is not None
    queues = {
      q.code: q for q in await session.scalars(select(Queue).where(Queue.city_id == city.id))
    }
    user = await users.upsert_user(session, telegram_id, None, 'Тест')
    home = await subscriptions.add_subscription(session, user.id, queues['1.1'].id, 'Дім')
    work = await subscriptions.add_subscription(session, user.id, queues['4.2'].id, 'Робота')
    if await schedules.get_latest_schedule(session, city.id, city_today(city)) is None:
      await schedules.add_schedule_version(
        session, city.id, city_today(city), 'f' * 64, TEST_SOURCE, 'raw',
        dt.datetime.now(dt.UTC), [IntervalRow(queues['1.1'].id, 600, 720)],
      )  # fmt: skip
    return [home.id, work.id]


def buttons(markup: object) -> list[list[str]]:
  assert isinstance(markup, InlineKeyboardMarkup)
  return [[b.text for b in row] for row in markup.inline_keyboard]


async def test_no_locations(setup: tuple[Dispatcher, Bot, FakeSession]) -> None:
  dispatcher, bot, fake = setup
  await dispatcher.feed_update(bot, message_update(USER, texts.BUTTON_MY_SCHEDULE))
  assert fake.sent()[-1].text == texts.NO_LOCATIONS


async def test_schedule_screen_and_navigation(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  home, work = await prepare(session_factory)

  await dispatcher.feed_update(bot, message_update(USER, '/schedule'))
  [screen] = fake.sent()
  assert screen.text.startswith('🏠 <b>Дім · Хмельницький · підчерга 1.1</b>\n📅 Сьогодні')
  assert buttons(screen.reply_markup) == [
    [f'• {texts.BUTTON_TODAY} •', texts.BUTTON_TOMORROW],
    [texts.BUTTON_REFRESH],
    ['📍 Робота · 4.2'],
  ]

  started = time.perf_counter()
  await dispatcher.feed_update(bot, callback_update(USER, f'sched:{home}:1'))
  assert time.perf_counter() - started < 1
  tomorrow = fake.edits()[-1]
  assert '📅 Завтра' in tomorrow.text
  assert 'Графік на цей день ще не опубліковано' in tomorrow.text

  # Перемикач локацій зберігає обраний день
  await dispatcher.feed_update(bot, callback_update(USER, f'sched:{work}:1'))
  switched = fake.edits()[-1]
  assert switched.text.startswith('🏢 <b>Робота · Хмельницький · підчерга 4.2</b>\n📅 Завтра')
  assert buttons(switched.reply_markup)[2] == ['📍 Дім · 1.1']
  assert len(fake.sent()) == 1  # нових повідомлень немає, лише редагування


async def test_refresh_without_changes(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  home, _ = await prepare(session_factory)
  fake.edit_error = 'Bad Request: message is not modified: specified new message content ...'

  await dispatcher.feed_update(bot, callback_update(USER, f'sched:{home}:0'))

  assert [a.text for a in fake.answers()] == [texts.UP_TO_DATE]
  assert fake.sent() == []


async def test_other_edit_errors_are_not_hidden(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  home, _ = await prepare(session_factory)
  fake.edit_error = 'Bad Request: message to edit not found'

  await dispatcher.feed_update(bot, callback_update(USER, f'sched:{home}:0'))

  assert [(a.text, a.show_alert) for a in fake.answers()] == [(texts.ERROR, True)]


async def test_foreign_location(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  foreign, _ = await prepare(session_factory, STRANGER.id)

  await dispatcher.feed_update(bot, callback_update(USER, f'sched:{foreign}:0'))

  assert fake.answers()[-1].text == texts.LOCATION_NOT_FOUND
  assert fake.edits() == []
