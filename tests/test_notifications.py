import datetime as dt
from collections.abc import AsyncIterator

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter
from aiogram.methods import SendMessage
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from bot.db.models import (
  City,
  Notification,
  NotificationKind,
  NotificationStatus,
  Queue,
  Schedule,
  User,
)
from bot.db.repositories import subscriptions, users
from bot.domain.schedule import DaySchedule, Interval
from bot.services.notifications import enqueue_schedule_events
from bot.services.schedules import ScheduleChanged, store_schedules
from bot.services.views import city_today
from bot.telegram import texts
from bot.telegram.sender import NotificationSender
from tests.telegram_helpers import FakeSession, make_bot

HOME, NEIGHBOUR, MUTED = 940_001, 940_002, 940_003
SOURCE = 'test://notifications'


class Env:
  def __init__(
    self, factory: async_sessionmaker[AsyncSession], bot: Bot, fake: FakeSession
  ) -> None:
    self.factory = factory
    self.fake = fake
    self.sender = NotificationSender(factory, bot, rate=1000, idle=0)
    self.city_id = 0
    self.date = dt.date.today()
    self.subs: dict[int, int] = {}

  async def store(
    self, queues: dict[str, list[Interval]], date: dt.date | None = None
  ) -> list[ScheduleChanged]:
    """Зберігає версію графіка й ставить сповіщення в чергу, як це робить ScheduleRefresher."""
    async with self.factory() as session, session.begin():
      day = DaySchedule(date or self.date, queues, SOURCE, 'raw')
      events = await store_schedules(session, self.city_id, [day], dt.datetime.now(dt.UTC))
      await enqueue_schedule_events(session, events)
    return events

  async def statuses(self) -> dict[int, list[tuple[NotificationKind, NotificationStatus]]]:
    async with self.factory() as session:
      rows = await session.scalars(
        select(Notification)
        .where(Notification.subscription_id.in_(self.subs.values()))
        .order_by(Notification.id)
      )
      by_sub = {sub: telegram_id for telegram_id, sub in self.subs.items()}
      result: dict[int, list[tuple[NotificationKind, NotificationStatus]]] = {}
      for row in rows:
        result.setdefault(by_sub[row.subscription_id], []).append((row.kind, row.status))
      return result

  def sent_to(self) -> list[int]:
    return [int(m.chat_id) for m in self.fake.sent()]


def schedule(
  home: list[Interval], neighbour: list[Interval] | None = None
) -> dict[str, list[Interval]]:
  queues = {code: [] for code in ('2.1', '3.1', '3.2', '4.1', '4.2', '5.1', '5.2', '6.1', '6.2')}
  queues.update({'1.1': home, '1.2': neighbour or [Interval(0, 120)], '2.2': []})
  return queues  # type: ignore[return-value]


@pytest.fixture
async def env(engine: AsyncEngine) -> AsyncIterator[Env]:
  factory = async_sessionmaker(engine, expire_on_commit=False)
  bot, fake = make_bot()
  result = Env(factory, bot, fake)
  async with factory() as session, session.begin():
    city = await session.scalar(select(City).where(City.slug == 'khmelnytskyi'))
    assert city is not None
    result.city_id = city.id
    # Далека дата, щоб не перетинатися з іншими тестами
    result.date = city_today(city) + dt.timedelta(days=20)
    await session.execute(
      delete(Schedule).where(Schedule.city_id == city.id, Schedule.date == result.date)
    )
    queues = {
      q.code: q.id for q in await session.scalars(select(Queue).where(Queue.city_id == city.id))
    }
    for telegram_id, code in ((HOME, '1.1'), (NEIGHBOUR, '1.2'), (MUTED, '1.1')):
      user = await users.upsert_user(session, telegram_id, None, 'Тест')
      item = await subscriptions.add_subscription(session, user.id, queues[code], 'Дім')
      item.notify_changes = telegram_id != MUTED
      result.subs[telegram_id] = item.id
  yield result
  async with factory() as session, session.begin():
    await session.execute(delete(User).where(User.telegram_id.in_([HOME, NEIGHBOUR, MUTED])))
    await session.execute(delete(Schedule).where(Schedule.source_url == SOURCE))


async def test_new_schedule_goes_to_every_subscriber_of_the_city(env: Env) -> None:
  await env.store(schedule([Interval(600, 720)]))
  assert await env.sender.send_pending() == 2

  assert sorted(env.sent_to()) == [HOME, NEIGHBOUR]
  text = env.fake.sent()[0].text
  assert text.startswith(f'📢 <b>Опубліковано графік на {env.date:%d.%m}</b>')
  assert '⬛ 10:00 – 12:00' in text or '⬛ 00:00 – 02:00' in text
  assert MUTED not in await env.statuses()


async def test_change_of_one_queue_notifies_only_its_subscribers_once(env: Env) -> None:
  await env.store(schedule([Interval(600, 720)]))
  await env.sender.send_pending()
  env.fake.requests.clear()

  events = await env.store(schedule([Interval(660, 840)]))
  # Повторна обробка тих самих подій (наприклад, після рестарту) нічого не додає
  async with env.factory() as session, session.begin():
    assert await enqueue_schedule_events(session, events) == 0
  await env.sender.send_pending()
  await env.sender.send_pending()

  assert env.sent_to() == [HOME]
  text = env.fake.sent()[0].text
  assert text.startswith(
    f'🔔 <b>Графік на {env.date:%d.%m} змінено</b>\n\nБуло: <s>10:00–12:00</s>'
  )
  assert 'Стало: <b>11:00–14:00</b>' in text
  assert '⬛ 11:00 – 14:00  (3 год)' in text


async def test_unsent_change_is_replaced_by_newer_one(env: Env) -> None:
  await env.store(schedule([Interval(600, 720)]))
  await env.sender.send_pending()
  env.fake.requests.clear()

  await env.store(schedule([Interval(660, 840)]))
  await env.store(schedule([Interval(900, 960)]))
  await env.sender.send_pending()

  [message] = env.fake.sent()
  # «Було» це те, що користувач бачив востаннє, а не проміжна версія
  assert 'Було: <s>10:00–12:00</s>\nСтало: <b>15:00–16:00</b>' in message.text
  assert [s for _, s in (await env.statuses())[HOME]] == [
    NotificationStatus.SENT,
    NotificationStatus.SKIPPED,
    NotificationStatus.SENT,
  ]


async def test_change_reverted_before_sending_is_not_sent(env: Env) -> None:
  await env.store(schedule([Interval(600, 720)]))
  await env.sender.send_pending()
  env.fake.requests.clear()

  await env.store(schedule([Interval(660, 840)]))
  await env.store(schedule([Interval(600, 720)]))
  await env.sender.send_pending()

  assert env.fake.sent() == []


async def test_unseen_new_schedule_stays_published_after_change(env: Env) -> None:
  await env.store(schedule([Interval(600, 720)]))
  await env.store(schedule([Interval(660, 840)]))
  await env.sender.send_pending()

  messages = {int(m.chat_id): m.text for m in env.fake.sent()}
  assert messages[HOME].startswith('📢') and 'Було' not in messages[HOME]
  assert '⬛ 11:00 – 14:00' in messages[HOME]
  assert len(env.fake.sent()) == 2


async def test_past_dates_are_skipped(env: Env) -> None:
  env.date = dt.date.today() - dt.timedelta(days=3)
  async with env.factory() as session, session.begin():
    await session.execute(
      delete(Schedule).where(Schedule.city_id == env.city_id, Schedule.date == env.date)
    )
  await env.store(schedule([Interval(600, 720)]))

  assert await env.statuses() == {}


async def test_blocked_bot_retry_after_and_network_errors(env: Env) -> None:
  method = SendMessage(chat_id=0, text='')
  env.fake.send_errors = [
    TelegramRetryAfter(method=method, message='Too Many Requests', retry_after=0),
    TelegramForbiddenError(method=method, message='Forbidden: bot was blocked by the user'),
    TelegramNetworkError(method=method, message='timeout'),
  ]
  env.sender.max_attempts = 1
  await env.store(schedule([Interval(600, 720)]))

  # RetryAfter зупиняє прохід, сповіщення лишається в черзі
  assert await env.sender.send_pending() == 0
  await env.sender.send_pending()

  statuses = await env.statuses()
  assert {s for _, s in statuses[HOME] + statuses[NEIGHBOUR]} == {NotificationStatus.FAILED}
  async with env.factory() as session:
    blocked = [
      u.telegram_id
      for u in await session.scalars(
        select(User).where(User.is_bot_blocked, User.telegram_id.in_([HOME, NEIGHBOUR]))
      )
    ]
  assert len(blocked) == 1


def test_texts() -> None:
  today = dt.date(2026, 12, 7)
  assert (
    texts.schedule_published(dt.date(2026, 12, 8), today)
    == '📢 <b>Опубліковано графік на завтра</b>'
  )
  assert texts.schedule_changed(today, today) == '🔔 <b>Графік на сьогодні змінено</b>'
  assert texts.schedule_changed(dt.date(2026, 12, 10), today) == '🔔 <b>Графік на 10.12 змінено</b>'
