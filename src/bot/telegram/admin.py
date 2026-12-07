import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

logger = logging.getLogger(__name__)


class TelegramAdminNotifier:
  """Надсилає службові повідомлення всім адміністраторам з ADMIN_IDS."""

  def __init__(self, bot: Bot, admin_ids: list[int]) -> None:
    self.bot = bot
    self.admin_ids = admin_ids

  async def notify(self, text: str) -> None:
    if not self.admin_ids:
      logger.warning('ADMIN_IDS порожній, алерт не надіслано: %s', text)
      return
    for admin_id in self.admin_ids:
      try:
        await self.bot.send_message(admin_id, text)
      except TelegramAPIError:
        logger.exception('Не вдалося надіслати алерт адміну %s', admin_id)
