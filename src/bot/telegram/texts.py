"""Усі тексти бота. Повідомлення надсилаються з parse_mode=HTML, тож дані користувача екрануємо."""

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
  'help': 'Як користуватися ботом',
  'cancel': 'Скасувати поточну дію',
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
COMING_SOON = 'Ця функція з’явиться найближчим часом.'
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
MAX_SUBSCRIPTIONS = 10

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
    title = escape(label) if label else 'Без назви'
    lines.append(f'📍 {title}: {escape(city)}, підчерга {escape(queue)}')
  return '\n'.join(lines)
