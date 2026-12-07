from collections.abc import Collection

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from bot.db.models import Queue, Subscription, User


async def add_subscription(
  session: AsyncSession,
  user_id: int,
  queue_id: int,
  label: str | None = None,
  remind_minutes: int | None = None,
) -> Subscription:
  subscription = Subscription(
    user_id=user_id, queue_id=queue_id, label=label, remind_minutes=remind_minutes
  )
  session.add(subscription)
  await session.flush()
  return subscription


async def list_user_subscriptions(session: AsyncSession, user_id: int) -> list[Subscription]:
  """Підписки користувача разом з підчергою та містом."""
  result = await session.scalars(
    select(Subscription)
    .where(Subscription.user_id == user_id)
    .options(joinedload(Subscription.queue).joinedload(Queue.city))
    .order_by(Subscription.id)
  )
  return list(result)


async def delete_subscription(session: AsyncSession, user_id: int, subscription_id: int) -> bool:
  result = await session.execute(
    delete(Subscription).where(Subscription.id == subscription_id, Subscription.user_id == user_id)
  )
  return bool(getattr(result, 'rowcount', 0))


async def list_change_subscribers(
  session: AsyncSession, queue_ids: Collection[int]
) -> list[Subscription]:
  """Підписки, яким треба надіслати зміну графіка: увімкнені й користувач не заблокував бота."""
  if not queue_ids:
    return []
  result = await session.scalars(
    select(Subscription)
    .join(Subscription.user)
    .where(
      Subscription.queue_id.in_(queue_ids),
      Subscription.notify_changes,
      User.is_bot_blocked.is_(False),
    )
    .options(joinedload(Subscription.user))
    .order_by(Subscription.id)
  )
  return list(result)


async def count_user_subscriptions(session: AsyncSession, user_id: int) -> int:
  count = await session.scalar(
    select(func.count()).select_from(Subscription).where(Subscription.user_id == user_id)
  )
  return count or 0


async def find_subscription(
  session: AsyncSession, user_id: int, queue_id: int
) -> Subscription | None:
  return await session.scalar(
    select(Subscription).where(Subscription.user_id == user_id, Subscription.queue_id == queue_id)
  )


async def get_user_subscription(
  session: AsyncSession, user_id: int, subscription_id: int
) -> Subscription | None:
  """Підписка разом з підчергою та містом, лише якщо вона належить користувачу."""
  return await session.scalar(
    select(Subscription)
    .where(Subscription.id == subscription_id, Subscription.user_id == user_id)
    .options(joinedload(Subscription.queue).joinedload(Queue.city))
  )
