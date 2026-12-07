import datetime as dt
from collections.abc import AsyncIterator

import pytest
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.base import StorageKey
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from bot.db.models import City, Queue, Schedule, User
from bot.db.repositories import schedules, subscriptions, users
from bot.db.repositories.schedules import IntervalRow
from bot.services.views import city_today
from bot.telegram import keyboards, texts
from bot.telegram.app import create_dispatcher
from bot.telegram.handlers.locations import AddLocation
from tests.telegram_helpers import FakeSession, callback_update, make_bot, message_update, tg_user

USER = tg_user(910_001)
TEST_SOURCE = 'test://onboarding'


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
    await session.execute(delete(User).where(User.telegram_id == USER.id))
    await session.execute(delete(Schedule).where(Schedule.source_url == TEST_SOURCE))
    await session.execute(delete(City).where(City.slug.like('test-%')))


async def khmelnytskyi(session: AsyncSession) -> City:
  city = await session.scalar(select(City).where(City.slug == 'khmelnytskyi'))
  assert city is not None
  return city


async def add_today_schedule(factory: async_sessionmaker[AsyncSession]) -> None:
  async with factory() as session, session.begin():
    city = await khmelnytskyi(session)
    queue = await session.scalar(select(Queue).where(Queue.city_id == city.id, Queue.code == '1.1'))
    assert queue is not None
    await schedules.add_schedule_version(
      session, city.id, city_today(city), 'e' * 64, TEST_SOURCE, 'raw',
      dt.datetime.now(dt.UTC), [IntervalRow(queue.id, 720, 960), IntervalRow(queue.id, 1080, 1320)],
    )  # fmt: skip


def last_markup(fake: FakeSession) -> InlineKeyboardMarkup:
  for request in reversed(fake.requests):
    if isinstance(request, SendMessage | EditMessageText) and isinstance(
      request.reply_markup, InlineKeyboardMarkup
    ):
      return request.reply_markup
  raise AssertionError('Немає inline-клавіатури')


def last_text(fake: FakeSession) -> str:
  for request in reversed(fake.requests):
    if isinstance(request, SendMessage | EditMessageText):
      return request.text
  raise AssertionError('Немає повідомлень')


def button(markup: InlineKeyboardMarkup, text: str) -> str:
  for row in markup.inline_keyboard:
    for item in row:
      if item.text == text:
        assert item.callback_data is not None
        return item.callback_data
  raise AssertionError(f'Немає кнопки {text!r}')


def button_texts(markup: InlineKeyboardMarkup) -> list[list[str]]:
  return [[item.text for item in row] for row in markup.inline_keyboard]


async def click(dispatcher: Dispatcher, bot: Bot, fake: FakeSession, text: str) -> None:
  await dispatcher.feed_update(bot, callback_update(USER, button(last_markup(fake), text)))


async def test_start_to_schedule_in_three_clicks(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  await add_today_schedule(session_factory)

  await dispatcher.feed_update(bot, message_update(USER, '/start'))
  assert last_text(fake) == texts.CHOOSE_CITY

  await click(dispatcher, bot, fake, 'Хмельницький')
  grid = last_markup(fake)
  assert button_texts(grid)[:6] == [[f'{g}.1', f'{g}.2'] for g in range(1, 7)]
  assert grid.inline_keyboard[6][0].url == 'https://hoe.com.ua/shutdown/queue'

  await click(dispatcher, bot, fake, '1.1')
  await click(dispatcher, bot, fake, texts.BUTTON_LABEL_HOME)

  result = last_text(fake)
  assert result.startswith('✅ Локацію «Дім» (підчерга 1.1) додано.')
  # Позначки «минуло» / «зараз» залежать від поточного часу, тож перевіряємо початок рядків
  assert '⬛ 12:00 – 16:00  (4 год)' in result
  assert '⬛ 18:00 – 22:00  (4 год)' in result
  assert 'Без світла: 8 год · Зі світлом: 16 год' in result
  async with session_factory() as session:
    user = await users.get_user(session, USER.id)
    assert user is not None
    [subscription] = await subscriptions.list_user_subscriptions(session, user.id)
  assert (subscription.label, subscription.queue.code) == ('Дім', '1.1')


async def test_back_buttons(setup: tuple[Dispatcher, Bot, FakeSession]) -> None:
  dispatcher, bot, fake = setup
  await dispatcher.feed_update(bot, message_update(USER, '/start'))
  await click(dispatcher, bot, fake, 'Хмельницький')
  await click(dispatcher, bot, fake, '2.2')
  assert 'підчерга <b>2.2</b>' in last_text(fake)

  await click(dispatcher, bot, fake, texts.BUTTON_BACK)
  assert last_text(fake).startswith('<b>Хмельницький</b>')
  await click(dispatcher, bot, fake, texts.BUTTON_BACK)
  assert last_text(fake) == texts.CHOOSE_CITY


async def test_custom_label_and_duplicate(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  await dispatcher.feed_update(bot, message_update(USER, '/start'))
  await click(dispatcher, bot, fake, 'Хмельницький')
  await click(dispatcher, bot, fake, '3.1')

  await dispatcher.feed_update(bot, message_update(USER, '  Дача   <батьків> '))
  result = last_text(fake)
  assert result.startswith('✅ Локацію «Дача &lt;батьків&gt;» (підчерга 3.1) додано.')
  assert 'Графік на цей день ще не опубліковано' in result

  # Повторне додавання тієї ж підчерги не створює дубль
  await dispatcher.feed_update(bot, message_update(USER, texts.BUTTON_MY_LOCATIONS))
  await click(dispatcher, bot, fake, texts.BUTTON_ADD_LOCATION)
  await click(dispatcher, bot, fake, 'Хмельницький')
  await click(dispatcher, bot, fake, '3.1')
  await click(dispatcher, bot, fake, texts.BUTTON_LABEL_WORK)
  assert last_text(fake).startswith('Підчерга 3.1 вже є у ваших локаціях: «Дача &lt;батьків&gt;».')
  async with session_factory() as session:
    user = await users.get_user(session, USER.id)
    assert user is not None
    assert await subscriptions.count_user_subscriptions(session, user.id) == 1


async def test_label_too_long_keeps_state(setup: tuple[Dispatcher, Bot, FakeSession]) -> None:
  dispatcher, bot, fake = setup
  key = StorageKey(bot_id=bot.id, chat_id=USER.id, user_id=USER.id)
  await dispatcher.feed_update(bot, message_update(USER, '/start'))
  await click(dispatcher, bot, fake, 'Хмельницький')
  await click(dispatcher, bot, fake, '1.2')

  await dispatcher.feed_update(bot, message_update(USER, 'я' * 65))
  assert last_text(fake) == texts.LABEL_TOO_LONG
  assert await dispatcher.storage.get_state(key) == AddLocation.label.state

  # Кнопка меню виходить з діалогу
  await dispatcher.feed_update(bot, message_update(USER, texts.BUTTON_MY_SCHEDULE))
  assert last_text(fake) == texts.NO_LOCATIONS
  assert await dispatcher.storage.get_state(key) is None


async def test_new_city_appears_and_inactive_is_hidden(
  setup: tuple[Dispatcher, Bot, FakeSession], session_factory: async_sessionmaker[AsyncSession]
) -> None:
  dispatcher, bot, fake = setup
  async with session_factory() as session, session.begin():
    session.add(City(slug='test-ternopil', name='Тернопіль', provider_key='test-none'))
    hidden = City(slug='test-hidden', name='Приховане', provider_key='test-none', is_active=False)
    session.add(hidden)

  await dispatcher.feed_update(bot, message_update(USER, '/start'))
  cities = [name for row in button_texts(last_markup(fake)) for name in row]
  assert 'Тернопіль' in cities and 'Приховане' not in cities
  assert cities == sorted(cities, key=keyboards.alphabetical_key)

  # Місто без провайдера: сітка без кнопки «Не знаю свою чергу»
  await click(dispatcher, bot, fake, 'Тернопіль')
  assert button_texts(last_markup(fake)) == [[texts.BUTTON_BACK]]

  stale = callback_update(USER, f'city:{hidden.id}')
  await dispatcher.feed_update(bot, stale)
  assert fake.answers()[-1].text == texts.CITY_UNAVAILABLE


async def test_my_locations_list(setup: tuple[Dispatcher, Bot, FakeSession]) -> None:
  dispatcher, bot, fake = setup
  await dispatcher.feed_update(bot, message_update(USER, '/locations'))
  assert last_text(fake) == texts.NO_LOCATIONS

  await click(dispatcher, bot, fake, texts.BUTTON_ADD_LOCATION)
  await click(dispatcher, bot, fake, 'Хмельницький')
  await click(dispatcher, bot, fake, '6.2')
  await click(dispatcher, bot, fake, texts.BUTTON_LABEL_WORK)
  await dispatcher.feed_update(bot, message_update(USER, texts.BUTTON_MY_LOCATIONS))

  assert last_text(fake).startswith('<b>Мої локації</b>\n\n📍 Робота: Хмельницький, підчерга 6.2')
  assert button_texts(last_markup(fake)) == [['📍 Робота · 6.2'], [texts.BUTTON_ADD_LOCATION]]
