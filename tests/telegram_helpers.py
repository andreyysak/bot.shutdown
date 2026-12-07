"""Бот без мережі: запити до Bot API записуються, update-и подаються напряму в Dispatcher."""

import datetime as dt
import itertools
from collections.abc import AsyncGenerator
from typing import Any

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import (
  AnswerCallbackQuery,
  EditMessageText,
  GetMe,
  SendMessage,
  TelegramMethod,
)
from aiogram.types import (
  CallbackQuery,
  Chat,
  ChatMemberBanned,
  ChatMemberMember,
  ChatMemberUpdated,
  Message,
  Update,
  User,
)

BOT_USER = User(id=42, is_bot=True, first_name='Bot', username='test_bot')
NOW = dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC)
_ids = itertools.count(1)


class FakeSession(BaseSession):
  def __init__(self) -> None:
    super().__init__()
    self.requests: list[TelegramMethod[Any]] = []
    # Якщо задано, редагування повідомлення завершується TelegramBadRequest з цим текстом
    self.edit_error: str | None = None
    # Якщо задано, наступні SendMessage завершуються цими помилками по черзі
    self.send_errors: list[Exception] = []

  async def make_request(
    self,
    bot: Bot,
    method: TelegramMethod[Any],
    timeout: int | None = None,  # noqa: ASYNC109  сигнатура з aiogram
  ) -> Any:
    self.requests.append(method)
    if isinstance(method, EditMessageText) and self.edit_error is not None:
      raise TelegramBadRequest(method=method, message=self.edit_error)
    if isinstance(method, GetMe):
      return BOT_USER
    if isinstance(method, SendMessage):
      if self.send_errors:
        raise self.send_errors.pop(0)
      return Message(
        message_id=next(_ids),
        date=NOW,
        chat=Chat(id=int(method.chat_id), type='private'),
        from_user=BOT_USER,
        text=method.text,
      )
    return True

  async def close(self) -> None:
    pass

  async def stream_content(
    self,
    url: str,
    headers: dict[str, Any] | None = None,
    timeout: int = 30,  # noqa: ASYNC109
    chunk_size: int = 65536,
    raise_for_status: bool = True,
  ) -> AsyncGenerator[bytes, None]:
    raise NotImplementedError
    yield b''

  def sent(self) -> list[SendMessage]:
    return [r for r in self.requests if isinstance(r, SendMessage)]

  def edits(self) -> list[EditMessageText]:
    return [r for r in self.requests if isinstance(r, EditMessageText)]

  def answers(self) -> list[AnswerCallbackQuery]:
    return [r for r in self.requests if isinstance(r, AnswerCallbackQuery)]


def make_bot() -> tuple[Bot, FakeSession]:
  session = FakeSession()
  return Bot('42:TEST', session=session), session


def tg_user(user_id: int, first_name: str = 'Андрій') -> User:
  return User(id=user_id, is_bot=False, first_name=first_name, username=f'user{user_id}')


def message_update(user: User, text: str) -> Update:
  return Update(
    update_id=next(_ids),
    message=Message(
      message_id=next(_ids),
      date=NOW,
      chat=Chat(id=user.id, type='private'),
      from_user=user,
      text=text,
    ),
  )


def callback_update(user: User, data: str) -> Update:
  message = Message(
    message_id=next(_ids), date=NOW, chat=Chat(id=user.id, type='private'), from_user=BOT_USER
  )
  return Update(
    update_id=next(_ids),
    callback_query=CallbackQuery(
      id=str(next(_ids)), from_user=user, chat_instance='ci', message=message, data=data
    ),
  )


def membership_update(user: User, blocked: bool) -> Update:
  old: ChatMemberMember | ChatMemberBanned = ChatMemberMember(user=BOT_USER)
  new: ChatMemberMember | ChatMemberBanned = ChatMemberBanned(user=BOT_USER, until_date=NOW)
  if not blocked:
    old, new = new, old
  return Update(
    update_id=next(_ids),
    my_chat_member=ChatMemberUpdated(
      chat=Chat(id=user.id, type='private'),
      from_user=user,
      date=NOW,
      old_chat_member=old,
      new_chat_member=new,
    ),
  )
