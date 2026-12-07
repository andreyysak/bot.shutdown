"""Усі тексти бота. Повідомлення надсилаються з parse_mode=HTML, тож дані користувача екрануємо."""

import datetime as dt
from html import escape

BUTTON_MY_SCHEDULE = '💡 Мій графік'
BUTTON_MY_LOCATIONS = '📍 Мої локації'
BUTTON_SETTINGS = '⚙️ Налаштування'
BUTTON_CANCEL = '✖️ Скасувати'
BUTTON_BACK = '⬅️ Назад'
MENU_BUTTONS = frozenset({BUTTON_MY_SCHEDULE, BUTTON_MY_LOCATIONS, BUTTON_SETTINGS, BUTTON_CANCEL})

COMMANDS = {
  'start': 'Головне меню',
  'schedule': 'Мій графік',
  'locations': 'Мої локації',
  'settings': 'Налаштування',
  'help': 'Як користуватися ботом',
  'cancel': 'Скасувати поточну дію',
  'delete_me': 'Видалити мої дані',
}


def welcome(first_name: str | None) -> str:
  greeting = f'Вітаю, {escape(first_name)}!' if first_name else 'Вітаю!'
  return (
    f'{greeting}\n\n'
    'Я надсилаю графіки погодинних відключень світла для вашої підчерги '
    'і повідомляю, коли графік змінюється.\n\n'
    'Зараз підтримується Хмельницька область. Оберіть дію в меню нижче.'
  )


HELP = (
  '<b>Як користуватися ботом</b>\n\n'
  f'{BUTTON_MY_LOCATIONS}: додайте місто та підчергу. Будинок може належати до кількох '
  'підчерг, тому локацій може бути кілька.\n'
  f'{BUTTON_MY_SCHEDULE}: графік відключень на сьогодні та завтра.\n'
  f'{BUTTON_SETTINGS}: сповіщення та видалення ваших даних.\n\n'
  'Коли графік вашої підчерги зміниться, я надішлю новий автоматично.\n\n'
  '/cancel скасовує поточну дію.'
)

MAIN_MENU = 'Головне меню.'
CANCELLED = 'Дію скасовано.'
NOTHING_TO_CANCEL = 'Немає дії, яку можна скасувати.'
UNKNOWN_INPUT = 'Не зрозумів повідомлення. Скористайтеся меню нижче або командою /help.'
ERROR = 'Сталася помилка. Спробуйте ще раз трохи згодом.'
TOO_MANY_REQUESTS = 'Занадто часто. Зачекайте секунду.'


# Онбординг і локації

BUTTON_ADD_LOCATION = '➕ Додати локацію'
BUTTON_UNKNOWN_QUEUE = '❓ Не знаю свою чергу'
BUTTON_LABEL_HOME = '🏠 Дім'
BUTTON_LABEL_WORK = '🏢 Робота'
LABELS = {'home': 'Дім', 'work': 'Робота'}
MAX_LABEL_LENGTH = 64
MAX_SUBSCRIPTIONS = 5

CHOOSE_CITY = 'Оберіть місто або область:'
NO_CITIES = 'Наразі немає доступних міст. Спробуйте пізніше.'
CITY_UNAVAILABLE = 'Це місто зараз недоступне. Оберіть інше.'
QUEUE_UNAVAILABLE = 'Цієї підчерги вже немає. Оберіть іншу.'
LABEL_TOO_LONG = f'Назва задовга, максимум {MAX_LABEL_LENGTH} символів. Спробуйте коротше.'
LABEL_EXPECTED = 'Надішліть назву локації текстом або оберіть кнопку.'
TOO_MANY_SUBSCRIPTIONS = (
  f'У вас уже {MAX_SUBSCRIPTIONS} локацій. Видаліть непотрібну в налаштуваннях, щоб додати нову.'
)
NO_LOCATIONS = 'У вас ще немає локацій. Додайте першу, щоб отримувати графік.'


def choose_queue(city_name: str) -> str:
  return (
    f'<b>{escape(city_name)}</b>\n\n'
    'Оберіть свою підчергу. Її вказано в рахунку за електроенергію або на сайті обленерго.'
  )


def choose_label(city_name: str, queue_code: str) -> str:
  return (
    f'<b>{escape(city_name)}</b>, підчерга <b>{escape(queue_code)}</b>\n\n'
    'Як назвати цю локацію? Оберіть варіант або надішліть свою назву.'
  )


def location_added(label: str, queue_code: str) -> str:
  return f'✅ Локацію «{escape(label)}» (підчерга {escape(queue_code)}) додано.'


def location_exists(label: str | None, queue_code: str) -> str:
  name = f'«{escape(label)}»' if label else 'локація'
  return f'Підчерга {escape(queue_code)} вже є у ваших локаціях: {name}.'


def locations_list(items: list[tuple[str | None, str, str]]) -> str:
  """items: (назва, місто, підчерга)."""
  lines = ['<b>Мої локації</b>', '']
  for label, city, queue in items:
    lines.append(f'📍 {location_name(label)}: {escape(city)}, підчерга {escape(queue)}')
  lines += ['', 'Оберіть локацію, щоб змінити її налаштування.']
  return '\n'.join(lines)


def location_name(label: str | None) -> str:
  return escape(label) if label else 'Без назви'


# Керування локацією

REMINDER_OPTIONS = (None, 15, 30, 60)
BUTTON_TO_LIST = '⬅️ До списку'
BUTTON_RENAME = '✏️ Перейменувати'
BUTTON_CHANGE_QUEUE = '🔀 Змінити підчергу'
BUTTON_DELETE = '🗑 Видалити'
BUTTON_CONFIRM_DELETE = '🗑 Так, видалити'
BUTTON_KEEP = 'Ні, залишити'
LOCATION_NOT_FOUND = 'Цієї локації вже немає.'
RENAME_PROMPT = 'Надішліть нову назву локації.'
QUEUE_TAKEN = 'Ця підчерга вже є в іншій вашій локації.'


def reminder_label(minutes: int | None) -> str:
  return f'за {minutes} хв' if minutes else 'вимкнено'


def button_notify(enabled: bool) -> str:
  return f'🔔 Сповіщення: {"так" if enabled else "ні"}'


def button_reminder(minutes: int | None) -> str:
  return f'⏰ Нагадування: {reminder_label(minutes)}'


def location_card(
  label: str | None, city: str, queue: str, notify: bool, remind_minutes: int | None
) -> str:
  return (
    f'📍 <b>{location_name(label)}</b>\n'
    f'{escape(city)}, підчерга {escape(queue)}\n\n'
    f'🔔 Сповіщення про зміни графіка: {"увімкнено" if notify else "вимкнено"}\n'
    f'⏰ Нагадування перед відключенням: {reminder_label(remind_minutes)}'
  )


def confirm_delete_location(label: str | None) -> str:
  return f'Видалити локацію «{location_name(label)}»? Сповіщення для неї більше не надходитимуть.'


def location_deleted(label: str | None) -> str:
  return f'Локацію «{location_name(label)}» видалено.'


def choose_new_queue(label: str | None, current: str) -> str:
  return f'Локація «{location_name(label)}», зараз підчерга {escape(current)}. Оберіть нову:'


# Налаштування

BUTTON_LOCATIONS = '📍 Мої локації'
BUTTON_DELETE_ME = '🗑 Видалити мої дані'
BUTTON_CONFIRM_DELETE_ME = '🗑 Так, видалити все'


def button_quiet_hours(enabled: bool) -> str:
  return f'🌙 Тихі години: {"так" if enabled else "ні"}'


def settings(quiet_hours: bool) -> str:
  state = 'увімкнено' if quiet_hours else 'вимкнено'
  return (
    '<b>Налаштування</b>\n\n'
    f'🌙 Тихі години: {state}. З 23:00 до 07:00 повідомлення надходять без звуку.'
  )


CONFIRM_DELETE_ME = (
  'Видалити всі ваші дані: локації, налаштування та історію сповіщень? '
  'Скасувати це неможливо. Щоб користуватися ботом знову, надішліть /start.'
)
DATA_DELETED_SHORT = '✅ Дані видалено.'
DATA_DELETED = 'Ваші дані видалено. Щоб почати знову, надішліть /start.'
DELETE_CANCELLED = 'Видалення скасовано.'


# Мій графік

BUTTON_TODAY = '📅 Сьогодні'
BUTTON_TOMORROW = '📅 Завтра'
BUTTON_REFRESH = '🔄 Оновити'
UP_TO_DATE = '✅ Графік актуальний'


# Сповіщення про графік


def _when(date: dt.date, today: dt.date) -> str:
  return {0: 'сьогодні', 1: 'завтра'}.get((date - today).days, f'{date:%d.%m}')


def schedule_published(date: dt.date, today: dt.date) -> str:
  return f'📢 <b>Опубліковано графік на {_when(date, today)}</b>'


def schedule_changed(date: dt.date, today: dt.date) -> str:
  return f'🔔 <b>Графік на {_when(date, today)} змінено</b>'
