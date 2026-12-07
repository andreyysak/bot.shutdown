"""Наскрізний сценарій: фікстури hoe.com.ua -> парсер -> MySQL -> diff -> outbox -> fake Telegram.

Мережа замінена httpx.MockTransport, Telegram фейковою сесією: реальних запитів немає.
"""

import datetime as dt
import functools
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from bot.db.models import City, FetchLog, Queue, Schedule, User
from bot.db.repositories import subscriptions, users
from bot.providers import common, hoe
from bot.services.notifications import enqueue_schedule_events
from bot.services.refresh import CityRef, ScheduleRefresher
from bot.telegram.sender import NotificationSender
from tests.telegram_helpers import FakeSession, make_bot

FIXTURES = Path(__file__).parent / 'fixtures' / 'hoe'
TODAY = dt.date(2026, 12, 7)
NOW = dt.datetime(2026, 12, 7, 10, 0, tzinfo=ZoneInfo('Europe/Kyiv')).astimezone(dt.UTC)
FIRST, SECOND = 950_001, 950_002
OLD_LINE = 'Підчерга 1.1 – 12:00-16:00; 18:00-22:00.'
NEW_LINE = 'Підчерга 1.1 – 13:00-16:00; 18:00-22:00.'


class Admin:
  def __init__(self) -> None:
    self.alerts: list[str] = []

  async def notify(self, text: str) -> None:
    self.alerts.append(text)


def fixture(name: str) -> str:
  return (FIXTURES / name).read_text(encoding='utf-8')


def site(pages: dict[str, str]) -> Callable[[httpx.Request], httpx.Response]:
  def handler(request: httpx.Request) -> httpx.Response:
    if request.url.host != 'hoe.com.ua':
      raise AssertionError(f'Несподіваний запит: {request.url}')
    content = pages.get(request.url.path)
    return httpx.Response(404) if content is None else httpx.Response(200, text=content)

  return handler


def pages(*, changed: bool) -> dict[str, str]:
  page = fixture('page_2026-12-07_updates.html')
  post = fixture('post_2026-12-07_updates.html')
  if changed:
    # Найновіший блок іде першим: змінюємо лише підчергу 1.1 у ньому
    assert OLD_LINE in page and OLD_LINE in post
    page, post = page.replace(OLD_LINE, NEW_LINE, 1), post.replace(OLD_LINE, NEW_LINE, 1)
  news = '<a href="/post/prognoz-gpv-na-8-grudnja.html">x</a>' + fixture('news_2026-12-07.html')
  return {
    '/page/pogodinni-vidkljuchennja': page,
    '/post/novini-kompaniji': news,
    '/post/prognoz-gpv-na-7-grudnja.html': post,
    '/post/prognoz-gpv-na-8-grudnja.html': fixture('post_2026-12-08_tomorrow.html'),
  }


@pytest.fixture
async def world(
  engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[
  tuple[async_sessionmaker[AsyncSession], CityRef, FakeSession, NotificationSender]
]:
  monkeypatch.setattr(common, 'RETRY_DELAY_SECONDS', 0)
  monkeypatch.setattr(hoe.HoeProvider, 'today', lambda self: TODAY)
  factory = async_sessionmaker(engine, expire_on_commit=False)
  dates = [TODAY, TODAY + dt.timedelta(days=1)]

  async def cleanup(session: AsyncSession, city_id: int) -> None:
    await session.execute(delete(User).where(User.telegram_id.in_([FIRST, SECOND])))
    await session.execute(
      delete(Schedule).where(Schedule.city_id == city_id, Schedule.date.in_(dates))
    )
    await session.execute(delete(FetchLog).where(FetchLog.city_id == city_id))

  async with factory() as session, session.begin():
    city = await session.scalar(select(City).where(City.slug == 'khmelnytskyi'))
    assert city is not None
    await cleanup(session, city.id)
    queues = {
      q.code: q.id for q in await session.scalars(select(Queue).where(Queue.city_id == city.id))
    }
    for telegram_id, code in ((FIRST, '1.1'), (SECOND, '2.1')):
      user = await users.upsert_user(session, telegram_id, None, 'Тест')
      await subscriptions.add_subscription(session, user.id, queues[code], 'Дім')
    ref = CityRef(city.id, city.name, city.provider_key)

  bot, fake = make_bot()
  sender = NotificationSender(factory, bot, rate=1000, idle=0, clock=lambda: NOW)
  yield factory, ref, fake, sender
  async with factory() as session, session.begin():
    await cleanup(session, ref.id)


async def test_from_site_to_telegram(
  world: tuple[async_sessionmaker[AsyncSession], CityRef, FakeSession, NotificationSender],
) -> None:
  factory, city, fake, sender = world
  admin = Admin()

  async def refresh(changed: bool) -> None:
    async with httpx.AsyncClient(
      transport=httpx.MockTransport(site(pages(changed=changed)))
    ) as http:
      refresher = ScheduleRefresher(
        factory,
        http,
        admin,
        interval=300,
        on_events=functools.partial(enqueue_schedule_events, now=NOW),
        clock=lambda: NOW,
      )
      await refresher.refresh_city(city)
    await sender.send_pending()

  # 1. Перші графіки на сьогодні й завтра отримують підписники обох підчерг
  await refresh(changed=False)
  first = [(int(m.chat_id), m.text.split('\n')[0]) for m in fake.sent()]
  assert sorted(first) == [
    (FIRST, '📢 <b>Опубліковано графік на завтра</b>'),
    (FIRST, '📢 <b>Опубліковано графік на сьогодні</b>'),
    (SECOND, '📢 <b>Опубліковано графік на завтра</b>'),
    (SECOND, '📢 <b>Опубліковано графік на сьогодні</b>'),
  ]
  today_text = next(m.text for m in fake.sent() if m.chat_id == FIRST and 'сьогодні' in m.text)
  assert '💡 Зараз світло <b>є</b> (за графіком)' in today_text
  assert '⏳ Вимкнення о 12:00, через 2 год' in today_text
  fake.requests.clear()

  # 2. Змінилась лише підчерга 1.1: повідомлення отримує тільки її підписник, один раз
  await refresh(changed=True)
  [changed] = fake.sent()
  assert changed.chat_id == FIRST
  assert changed.text.startswith(
    '🔔 <b>Графік на сьогодні змінено</b>\n\n'
    'Було: <s>12:00–16:00, 18:00–22:00</s>\n'
    'Стало: <b>13:00–16:00, 18:00–22:00</b>'
  )
  fake.requests.clear()

  # 3. Ті самі дані ще раз: нових версій і повідомлень немає
  await refresh(changed=True)
  assert fake.sent() == []
  assert admin.alerts == []
  async with factory() as session:
    versions = await session.scalars(
      select(Schedule.version).where(Schedule.city_id == city.id, Schedule.date == TODAY)
    )
    assert sorted(versions) == [1, 2]
