import datetime as dt
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.base import utcnow
from bot.db.models import Notification, NotificationKind, NotificationStatus


async def enqueue_notification(
  session: AsyncSession,
  subscription_id: int,
  kind: NotificationKind,
  dedup_key: str,
  payload: dict[str, Any],
) -> bool:
  """Ставить сповіщення в чергу. Повертає False, якщо таке вже є (той самий dedup_key)."""
  existing = await session.scalar(
    select(Notification.id).where(Notification.dedup_key == dedup_key)
  )
  if existing is not None:
    return False

  try:
    async with session.begin_nested():
      session.add(
        Notification(
          subscription_id=subscription_id, kind=kind, dedup_key=dedup_key, payload=payload
        )
      )
  except IntegrityError:
    # Паралельна вставка з тим самим ключем: перевіряємо, що конфлікт саме в dedup_key
    duplicate = await session.scalar(
      select(Notification.id).where(Notification.dedup_key == dedup_key)
    )
    if duplicate is None:
      raise
    return False
  return True


async def list_pending_notifications(session: AsyncSession, limit: int) -> list[Notification]:
  result = await session.scalars(
    select(Notification)
    .where(Notification.status == NotificationStatus.PENDING)
    .order_by(Notification.created_at, Notification.id)
    .limit(limit)
  )
  return list(result)


async def mark_notification(
  session: AsyncSession,
  notification_id: int,
  status: NotificationStatus,
  sent_at: dt.datetime | None = None,
) -> None:
  if status is NotificationStatus.SENT and sent_at is None:
    sent_at = utcnow()
  await session.execute(
    update(Notification)
    .where(Notification.id == notification_id)
    .values(status=status, sent_at=sent_at)
  )
