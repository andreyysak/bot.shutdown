from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import City, Queue


async def list_active_cities(session: AsyncSession) -> list[City]:
  result = await session.scalars(select(City).where(City.is_active).order_by(City.name))
  return list(result)


async def get_city_by_slug(session: AsyncSession, slug: str) -> City | None:
  return await session.scalar(select(City).where(City.slug == slug))


async def list_queues(session: AsyncSession, city_id: int) -> list[Queue]:
  result = await session.scalars(select(Queue).where(Queue.city_id == city_id).order_by(Queue.code))
  return list(result)


async def get_queue(session: AsyncSession, city_id: int, code: str) -> Queue | None:
  return await session.scalar(select(Queue).where(Queue.city_id == city_id, Queue.code == code))
