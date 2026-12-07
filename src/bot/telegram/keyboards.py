from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

from bot.telegram import texts


def main_menu() -> ReplyKeyboardMarkup:
  return ReplyKeyboardMarkup(
    keyboard=[
      [KeyboardButton(text=texts.BUTTON_MY_SCHEDULE)],
      [KeyboardButton(text=texts.BUTTON_MY_LOCATIONS), KeyboardButton(text=texts.BUTTON_SETTINGS)],
    ],
    resize_keyboard=True,
    is_persistent=True,
  )


def cancel_menu() -> ReplyKeyboardMarkup:
  return ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=texts.BUTTON_CANCEL)]], resize_keyboard=True
  )
