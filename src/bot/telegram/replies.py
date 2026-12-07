"""Відповідь на крок діалогу: однаково для повідомлення та натискання кнопки."""

from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message


async def reply(
  target: Message | CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None
) -> None:
  """Крок діалогу: у callback редагуємо те саме повідомлення, на текст відповідаємо новим."""
  if isinstance(target, Message):
    await target.answer(text, reply_markup=markup)
    return
  if isinstance(target.message, Message):
    await target.message.edit_text(text, reply_markup=markup)
  elif target.bot is not None:
    # Повідомлення застаре для редагування (старше 48 годин): надсилаємо нове
    await target.bot.send_message(target.from_user.id, text, reply_markup=markup)
  await target.answer()


async def alert(target: Message | CallbackQuery, text: str) -> None:
  if isinstance(target, CallbackQuery):
    await target.answer(text, show_alert=True)
  else:
    await target.answer(text)
