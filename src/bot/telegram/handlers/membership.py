import logging

from aiogram import F, Router
from aiogram.filters import KICKED, MEMBER, ChatMemberUpdatedFilter
from aiogram.types import ChatMemberUpdated
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.repositories import users

logger = logging.getLogger(__name__)


async def blocked(event: ChatMemberUpdated, session: AsyncSession) -> None:
  # Користувач заблокував бота: не надсилаємо йому розсилки, доки не розблокує
  await users.set_bot_blocked(session, event.from_user.id, True)
  logger.info('Користувач %s заблокував бота', event.from_user.id)


async def unblocked(event: ChatMemberUpdated, session: AsyncSession) -> None:
  await users.set_bot_blocked(session, event.from_user.id, False)


def create_router() -> Router:
  router = Router(name='membership')
  router.my_chat_member.filter(F.chat.type == 'private')
  router.my_chat_member.register(blocked, ChatMemberUpdatedFilter(KICKED))
  router.my_chat_member.register(unblocked, ChatMemberUpdatedFilter(MEMBER))
  return router
