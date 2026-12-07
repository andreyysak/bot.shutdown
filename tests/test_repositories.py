import datetime as dt

import pytest
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import FetchStatus, NotificationKind, NotificationStatus, Queue, User
from bot.db.repositories import cities, notifications, schedules, subscriptions, users
from bot.db.repositories.schedules import IntervalRow

KYIV_DATE = dt.date(2026, 12, 7)


async def _queue(session: AsyncSession, code: str) -> Queue:
  city = await cities.get_city_by_slug(session, 'khmelnytskyi')
  assert city is not None
  queue = await cities.get_queue(session, city.id, code)
  assert queue is not None
  return queue


async def _user(session: AsyncSession, telegram_id: int = 1001) -> User:
  return await users.upsert_user(session, telegram_id, 'tester', 'Тест')


async def test_seeded_city_and_queues(session: AsyncSession) -> None:
  active = {city.slug: city for city in await cities.list_active_cities(session)}
  assert {'khmelnytskyi': 'hoe', 'lviv': 'loe'}.items() <= {
    slug: city.provider_key for slug, city in active.items()
  }.items()

  for city in active.values():
    assert city.timezone == 'Europe/Kyiv'
    queues = await cities.list_queues(session, city.id)
    assert [queue.code for queue in queues][:3] == ['1.1', '1.2', '2.1']
    assert len(queues) == 12
    assert await cities.get_queue(session, city.id, '7.1') is None


async def test_upsert_user_updates_names_and_unblocks(session: AsyncSession) -> None:
  user = await users.upsert_user(session, 555, 'old', 'Старе')
  assert user.created_at.tzinfo == dt.UTC

  await users.set_bot_blocked(session, 555, True)
  updated = await users.upsert_user(session, 555, 'new', 'Нове')

  assert updated.id == user.id
  assert (updated.username, updated.first_name, updated.is_bot_blocked) == ('new', 'Нове', False)


async def test_user_can_hold_several_subscriptions(session: AsyncSession) -> None:
  user = await _user(session)
  home = await subscriptions.add_subscription(
    session, user.id, (await _queue(session, '1.1')).id, label='Дім'
  )
  await subscriptions.add_subscription(
    session, user.id, (await _queue(session, '3.2')).id, label='Робота'
  )

  listed = await subscriptions.list_user_subscriptions(session, user.id)
  assert [(s.label, s.queue.code, s.queue.city.slug) for s in listed] == [
    ('Дім', '1.1', 'khmelnytskyi'),
    ('Робота', '3.2', 'khmelnytskyi'),
  ]
  assert home.notify_changes is True

  with pytest.raises(IntegrityError):
    async with session.begin_nested():
      await subscriptions.add_subscription(session, user.id, home.queue_id)


async def test_delete_subscription_only_for_owner(session: AsyncSession) -> None:
  owner = await _user(session, 1)
  stranger = await _user(session, 2)
  subscription = await subscriptions.add_subscription(
    session, owner.id, (await _queue(session, '1.1')).id
  )

  assert await subscriptions.delete_subscription(session, stranger.id, subscription.id) is False
  assert await subscriptions.delete_subscription(session, owner.id, subscription.id) is True
  assert await subscriptions.list_user_subscriptions(session, owner.id) == []


async def test_change_subscribers_skip_blocked_and_muted(session: AsyncSession) -> None:
  queue = await _queue(session, '2.1')
  active = await _user(session, 10)
  blocked = await _user(session, 11)
  muted = await _user(session, 12)

  wanted = await subscriptions.add_subscription(session, active.id, queue.id)
  await subscriptions.add_subscription(session, blocked.id, queue.id)
  muted_subscription = await subscriptions.add_subscription(session, muted.id, queue.id)
  muted_subscription.notify_changes = False
  await users.set_bot_blocked(session, 11, True)
  await session.flush()

  found = await subscriptions.list_change_subscribers(session, [queue.id])
  assert [s.id for s in found] == [wanted.id]
  assert found[0].user.telegram_id == 10
  assert await subscriptions.list_change_subscribers(session, []) == []


async def test_delete_user_removes_subscriptions(session: AsyncSession) -> None:
  user = await _user(session)
  await subscriptions.add_subscription(session, user.id, (await _queue(session, '1.1')).id)

  await users.delete_user(session, user.telegram_id)
  session.expunge_all()

  assert await users.get_user(session, user.telegram_id) is None
  assert await subscriptions.list_user_subscriptions(session, user.id) == []


async def test_schedule_versions_and_intervals(session: AsyncSession) -> None:
  q11 = await _queue(session, '1.1')
  q12 = await _queue(session, '1.2')
  city_id = q11.city_id
  fetched_at = dt.datetime(2026, 12, 7, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=2)))

  first = await schedules.add_schedule_version(
    session, city_id, KYIV_DATE, 'a' * 64, 'https://hoe.com.ua/x', 'raw 1', fetched_at,
    [IntervalRow(q11.id, 660, 840)],
  )  # fmt: skip
  second = await schedules.add_schedule_version(
    session, city_id, KYIV_DATE, 'b' * 64, 'https://hoe.com.ua/x', 'raw 2', fetched_at,
    [IntervalRow(q12.id, 1260, 1440), IntervalRow(q11.id, 1020, 1260), IntervalRow(q11.id, 0, 60)],
  )  # fmt: skip
  assert (first.version, second.version) == (1, 2)
  session.expunge_all()

  latest = await schedules.get_latest_schedule(session, city_id, KYIV_DATE)
  assert latest is not None
  assert latest.version == 2
  assert latest.fetched_at == dt.datetime(2026, 12, 7, 7, 30, tzinfo=dt.UTC)
  assert [(i.queue_id, i.start_minute, i.end_minute) for i in latest.intervals] == [
    (q11.id, 0, 60),
    (q11.id, 1020, 1260),
    (q12.id, 1260, 1440),
  ]
  assert await schedules.get_latest_schedule(session, city_id, dt.date(2026, 12, 8)) is None


@pytest.mark.parametrize(('start', 'end'), [(-1, 60), (600, 600), (1200, 1441)])
async def test_interval_outside_day_is_rejected(
  session: AsyncSession, start: int, end: int
) -> None:
  queue = await _queue(session, '1.1')
  with pytest.raises(DBAPIError, match='minutes_range'):
    async with session.begin_nested():
      await schedules.add_schedule_version(
        session, queue.city_id, KYIV_DATE, 'c' * 64, 'u', 'raw', dt.datetime.now(dt.UTC),
        [IntervalRow(queue.id, start, end)],
      )  # fmt: skip


async def test_naive_datetime_is_rejected(session: AsyncSession) -> None:
  queue = await _queue(session, '1.1')
  with pytest.raises(Exception, match='часовим поясом'):
    async with session.begin_nested():
      await schedules.add_fetch_log(
        session, queue.city_id, dt.datetime(2026, 12, 7, 10), FetchStatus.OK
      )


async def test_notification_dedup_and_status(session: AsyncSession) -> None:
  user = await _user(session)
  subscription = await subscriptions.add_subscription(
    session, user.id, (await _queue(session, '1.1')).id
  )
  key = f'schedule:{subscription.id}:2026-12-07:v2'

  assert await notifications.enqueue_notification(
    session, subscription.id, NotificationKind.SCHEDULE_CHANGED, key, {'version': 2}
  )
  assert not await notifications.enqueue_notification(
    session, subscription.id, NotificationKind.SCHEDULE_CHANGED, key, {'version': 2}
  )

  pending = await notifications.list_pending_notifications(session, limit=10)
  assert [(n.dedup_key, n.payload) for n in pending] == [(key, {'version': 2})]

  await notifications.mark_notification(session, pending[0].id, NotificationStatus.SENT)
  session.expunge_all()
  assert await notifications.list_pending_notifications(session, limit=10) == []
