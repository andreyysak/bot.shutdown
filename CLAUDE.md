# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Telegram bot (Python, aiogram) for Ukrainian power outage schedules. A user picks a city and outage sub-queue; the bot sends the current schedule and a new one whenever that sub-queue changes. First city: Khmelnytskyi. Ternopil is next (the owner will provide its data source). Adding a city must stay cheap. A later phase detects actual power loss at the user's address.

The owner communicates in Ukrainian, and all bot-facing text is Ukrainian.

## Status

Done: BS-8 (tooling), BS-9 (config, logging), BS-10 (schema, models, migrations, repositories), BS-11 (provider contract and registry), BS-12 (Khmelnytskyi parser, `providers/hoe.py`), BS-13 (schedule versions and per-sub-queue diff: `domain/diff.py`, `services/schedules.py`), BS-14 (`services/refresh.py`: per-city refresh loop, `fetch_log`, backoff, admin alerts), BS-15 (aiogram skeleton: `/start`, `/help`, `/cancel`, main menu, blocking), BS-16 (onboarding: city → sub-queue → label → today's schedule, `handlers/locations.py`), BS-18 (location management, quiet hours, `/delete_me`: `handlers/manage.py`), BS-19 (schedule text: `domain/timeline.py`, `telegram/schedule_view.py`, `services/views.build_card`), BS-21 ("Мій графік" screen: `handlers/schedule.py`), BS-22 (change notifications: `services/notifications.py` enqueues on refresh events, `telegram/sender.py` sends with rate limit and retries), BS-28 (end-to-end test `tests/test_end_to_end.py`, CI in `.github/workflows/ci.yml`), BS-33 (preparation for many cities: alphabetical city picker, shared provider helpers in `providers/common.py`), BS-34 (Lviv, `providers/loe.py`, migration 0005), BS-35 (Odesa and the shared DTEK provider, `providers/dtek.py`, migration 0006), BS-39 (Zhytomyr, `providers/ztoe.py`, migration 0007), BS-40 (Rivne, `providers/roe.py`, migration 0008), BS-42 (Cherkasy, `providers/cherkasyoe.py`, migration 0009), BS-43 (Kropyvnytskyi, `providers/kiroe.py`, migration 0010). Next: epic BS-32, one ticket per oblast centre (BS-34…BS-54); BS-29 (deploy) is postponed by the owner. The package is `src/bot/` (project name `shutdown`). Commands:

- `uv sync`: install dependencies
- `uv run bot`: run the bot (console script `bot = "bot:main"`): refreshes schedules of active cities every `FETCH_INTERVAL_SECONDS` and alerts `ADMIN_IDS`, sends queued notifications, and runs Telegram polling, all in one process; stops on SIGTERM/SIGINT
- `uv run alembic upgrade head`: apply migrations; `uv run alembic revision --autogenerate --rev-id NNNN -m "..."` after model changes
- `uv run ruff check` / `uv run ruff format`: lint / format
- `uv run mypy src`: type check (strict)
- `uv run pytest`: all tests; a single test: `uv run pytest tests/test_smoke.py::test_settings_require_token_and_database_url`

Copy `.env.example` to `.env` for local settings. CI (GitHub Actions, MySQL 8.4 service) runs ruff, ruff format --check, mypy, migrations (upgrade, `alembic check`, downgrade, upgrade) and pytest on pushes to develop/main and on pull requests. Tests must not touch the network: an autouse fixture in `tests/conftest.py` allows only local hosts. Database tests use `TEST_DATABASE_URL` (a database whose name ends with `_test`; the tests drop its tables) and are skipped without it.

Code style: 2-space indent, single quotes (configured in ruff). Comments and docstrings are in Ukrainian.

## Workflow

- Claude implements the Jira tickets itself, in implementation order: take the ticket In Progress or the next To Do, implement it with tests, run ruff, mypy and pytest, then commit and push to `develop` (one commit per ticket, Conventional Commits, mention the ticket key).
- Commits must not contain a `Co-Authored-By: Claude` trailer or any other Claude attribution.

The backlog is in Jira project [BS](https://specter-service.atlassian.net/jira/software/projects/BS/boards/4): epics BS-1…BS-7, tasks BS-8…BS-31. Titles are numbered in implementation order, descriptions list dependencies and acceptance criteria, and label `mvp` marks the first release.

## Planned architecture

Stack: Python 3.12+, `uv`, aiogram 3, SQLAlchemy 2 async + Alembic, MySQL 8, httpx, Pillow, aiohttp (heartbeat API), pytest, ruff.

Deployment constraint: **no Docker**. The bot runs on a weak server shared with other projects, from a venv under systemd. Keep one process for the bot, scheduler and HTTP API, add no extra services (Redis, Celery), keep the database pool small, and don't change server-wide MySQL settings without checking the other projects. Local development uses a locally installed MySQL.

Package `src/bot/`:

- `providers/`: one module per data source, selected by `cities.provider_key`. Subclasses `ScheduleProvider` (`base.py`), sets `key`, decorates with `@register`, implements `fetch()` and optionally the `AddressLookup` methods. Use `common.py` for HTTP (`fetch_text`, `fetch_json`: retries, User-Agent, 4xx as `FetchError`), `normalize`, `parse_time_ranges` ("з 08:00 до 12:00", "08:00-12:00", leftover digits raise `ParseError`), `merge_intervals`, `MONTHS`, `guess_year`. `registry.py` imports every module of the package automatically; the core uses only `base` and `registry`, and a test enforces it.
- `domain/`: schedules, intervals, diffing. No aiogram or database imports.
- `db/`: models (`models.py`), `UtcDateTime` and naming convention (`base.py`), repositories (`repositories/`, plain async functions taking an `AsyncSession`; the caller owns the transaction).
- `services/`: schedule refresh, notifications, power monitoring.
- `telegram/`: `app.py` builds the Dispatcher (`create_dispatcher(session_factory, routers=[...])`), `texts.py` holds every user-facing string, `keyboards.py`, `middlewares.py` (DB session per update with commit/rollback, user upsert on messages and callbacks only, throttling), `handlers/` (each module exposes `create_router()`; feature routers are listed in `create_dispatcher` before the fallback; tests can add more via `routers=`). FSM storage is in memory. Handler tests feed updates through `tests/telegram_helpers.py` (fake Bot API session, real test database).
- `web/`: heartbeat endpoint.

Data flow: scheduler → provider → validate → store a new version only if the normalized data changed → per-sub-queue diff → notification outbox → rate-limited Telegram sender. User requests read from the database only.

Invariants:

- A fetch or parse failure never means "no outages". Keep the last known data and alert the admin.
- Adding a city needs a provider module and a data migration, with no changes in `domain/`, `services/` or `telegram/`.
- A user can hold several subscriptions, because one building can belong to several sub-queues.
- Intervals are minutes 0–1440 in the city's timezone (`Europe/Kyiv`); timestamps are UTC.
- Notifications are deduplicated by a database key so restarts do not resend them. An unsent notification for the same subscription and date is replaced by the newer one ("Було" stays what the user last saw); past dates are skipped.

## Adding a city

Owner's decision (2026-12-07): use only openly available sources. The bot identifies itself with its own User-Agent and does not work around anti-bot protection (Incapsula, 403). A blocked source waits for official access: an API, the company's Telegram channel or an agreement.

1. `providers/<key>.py` with fixtures of real responses in `tests/fixtures/<key>/` and parser tests (including an image-only or blocked response, which must raise, never mean "no outages").
2. A data migration inserting the city (`slug`, Ukrainian `name`, `provider_key`, `Europe/Kyiv`) and its sub-queue codes; downgrade deletes them. Copy `0002_seed_khmelnytskyi.py`.
3. A row in the sources table below and a section with what the source looks like.

## Sources (checked 2026-12-07 from the developer's network)

| City | Company | Source | Status |
| --- | --- | --- | --- |
| Хмельницький | Хмельницькобленерго | hoe.com.ua, HTML posts | done (`hoe`) |
| Львів | Львівобленерго | api.loe.lviv.ua/api/menu_items/{id}, JSON with HTML text | done (`loe`) |
| Одеса | ДТЕК ОЕМ | dtek-oem.com.ua/ua/shutdowns, `DisconSchedule.fact` JSON in page | done (`dtek_oem`) |
| Київ, Дніпро, Краматорськ | ДТЕК КЕМ, ДнЕМ, ДЕМ | dtek-*.com.ua/ua/shutdowns | Incapsula challenge |
| Житомир | Житомиробленерго | ztoe.com.ua/unhooking-search.php, HTML table coloured by half-hour | done (`ztoe`) |
| Рівне | Рівнеобленерго | roe.vsei.ua/disconnections, HTML table with ranges | done (`roe`) |
| Черкаси | Черкасиобленерго | cherkasyoblenergo.com/media, news posts with text | done (`cherkasyoe`) |
| Кропивницький | Кіровоградобленерго | public Telegram channel t.me/s/SvitloKropyvnytskyiMisto (the site has only volume forecasts) | done (`kiroe`) |
| Суми | Сумиобленерго | soe.com.ua, Next.js | 403 since 2026-12-07 evening |
| Івано-Франківськ, Луцьк, Ужгород, Чернівці, Вінниця, Харків, Миколаїв | обленерго | own sites | 403 |
| Чернігів, Полтава, Херсон, Запоріжжя | обленерго | own sites | timeout |
| Тернопіль | Тернопільобленерго | the owner will provide | BS-31 |

## DTEK sources (observed 2026-12-07)

`https://www.dtek-<oem|kem|dnem|dem>.com.ua/ua/shutdowns`, about 900 KB of HTML. The schedule is JavaScript in the page: `DisconSchedule.fact = {"data": {"<unix midnight, Kyiv>": {"GPV1.1": {"1": "yes", …, "24": "no"}}}, "update": "07.12.2026 21:21", "today": …}` with today and tomorrow.

- Hour `"1"` is 00:00–01:00. Values: `yes` light, `no` outage, `first` outage in the first 30 minutes, `second` in the second 30 minutes. `maybe`, `mfirst`, `msecond` exist only in the weekly forecast `DisconSchedule.preset` and are a `ParseError` in `fact`.
- Incapsula sometimes answers with a ~200-byte JS stub (`_Incapsula_Resource`); that is a `FetchError`. Odesa serves the page to the bot's honest User-Agent; Kyiv, Dnipro and Donetsk answered with the stub from the developer's network.
- Each company is a subclass of `DtekProvider` with its own `key` and `base_url`.

## Zhytomyr source (observed 2026-12-07)

`https://www.ztoe.com.ua/unhooking-search.php`, windows-1251 (the server sends `charset=cp1251`), about 480 KB. Under «Графіки погодинних відключень» and «Дата оновлення інформації - 22:00 07.12.2026» there is one table per date (today, sometimes tomorrow) with the date in the header and 48 half-hour columns `00:00-00:30` … `23:30-24:00`. Each row is a sub-queue (link `pidcherga_id`, bold code `1.1`) with 48 cells whose state is only the background colour: `#ff3333` outage, `#ffffff` light. An unknown colour or a wrong cell count is a `ParseError`. The tables sit inside layout tables, so the parser takes only the innermost ones (compare selectolax nodes by `mem_id`, `is` does not work).

## Rivne source (observed 2026-12-07)

`https://www.roe.vsei.ua/disconnections` (WordPress, about 180 KB). The table «Графік погодинних відключень (ГПВ)» has a row `Підчерга | 1.1 | … | 6.2`, then one row per date (`07.12.2026`, today and tomorrow) with cells listing `12:00 - 16:00` ranges separated by `<br>`. End of day is written `23:59` and read as 24:00. Below the table: `Оновлено: 07.12.2026 22:00`. The same table covers the city and the oblast. An empty cell has not been seen and is a `ParseError` for now.

## Cherkasy source (observed 2026-12-07)

News list `https://www.cherkasyoblenergo.com/media?lang=uk`, newest first. Schedules are posts titled `Графік погодинних відключень (ГПВ) на 8 грудня` or, after a change, `Оновлено графік … на 7 грудня` (slugs get `-1`, `-2`, …). The provider takes the newest post per date. A post has `div.post-meta-date` (`07.12.2026 21:26`, the year comes from it) and `div.post-article-body` with one `<p>` per sub-queue: `1.1&nbsp;06:00 - 08:00, 11:00 - 14:00`. The digits are split across `<span>`s, so the paragraph text is joined without a separator. Industrial limits (ГОП) are separate posts and ignored.

## Kropyvnytskyi source (observed 2026-12-07)

kiroe.com.ua publishes only volumes (`з 06:00 до 12:00 – 1,5 черги`). The per-sub-queue schedule goes to the official Telegram channel of the city grid, read through its public web preview `https://t.me/s/SvitloKropyvnytskyiMisto` (the last ~20 messages, oldest first; `div.tgme_widget_message[data-post]`, text in `div.tgme_widget_message_text` with `<br>`). Messages: `08.12.2026 за розпорядженням НЕК "Укренерго" буде діяти наступний графік … (ГПВ):` or `На 07.12.2026 … внесено зміни … станом на 18:38 07.12.2026:`, then `Черга 1.1: 10-13, 14-16, 22-24`. Bare hours mean whole hours, minutes appear as `09:30-11`, `16-18:30`. The newest message per date wins; messages without such a header (photos, announcements) are skipped; past dates are not parsed. Not yet seen: a cancellation message (it would be ignored and the last schedule kept).

## Lviv source (observed 2026-12-07)

API Platform behind `poweron.loe.lviv.ua`. `GET /api/menus?page=1&type=photo-grafic` lists menu items `Today`, `Tomorrow` and `Arhiv`. The whole menu is about 2.3 MB because of the archive, so the provider reads only `GET /api/menu_items/{id}` (Today 238, Tomorrow 256, about 4 KB each) and looks the ids up in the menu again on a 404 or a name mismatch.

- `rawHtml` holds `Графік погодинних відключень на 07.12.2026`, `Інформація станом на 18:40 07.12.2026`, then for all groups 1.1–6.2 either `Група 1.1. Електроенергії немає з 12:00 до 16:00, з 16:00 до 18:00.` or `Група 1.1. Електроенергія є.` (no outages).
- An empty `rawHtml` means not published yet. Image only (`imageUrl` without text) is a `ParseError` for today; for tomorrow it is skipped with a warning.
- After midnight `Today` can still hold yesterday and `Tomorrow` today, so the provider picks days by the date in the text; no schedule for today is a `ParseError`.
- The archive once had a broken entry with every group `з 00:00 до 00:00`; `parse_time_ranges` rejects `00:00-00:00`.

## Khmelnytskyi source (observed 2026-11-30, 2026-12-07)

Schedule: `https://hoe.com.ua/page/pogodinni-vidkljuchennja`, server-rendered HTML in `div.post`. Parser: `providers/hoe.py`, fixtures in `tests/fixtures/hoe/` (add a new one whenever the format surprises us).

- The post holds several blocks separated by `<hr>`, newest first: the initial schedule (date as `07.12.2026 р.`) and updates (`оновлено графік … на 7 грудня (оновлено з 10:00)`, day and month without a year, sometimes `7&nbsp;грудня`).
- A block headed `Додаткові години відсутності електроенергії` lists only some sub-queues; those hours are added to the previous schedule of that date. Every other block is a full schedule of all sub-queues 1.1–6.2.
- Lines are `<br />`-separated: `Підчерга 1.1 – 11:00-14:00; 17:00-21:00.` (en dash after the label, hyphen in ranges, `24:00` for end of day, trailing dot sometimes missing).
- Tomorrow's schedule is a separate `/post/...` page with an inconsistent slug (`prognoz-gpv-na-8-grudnja`, `pogodinni-vidkljuchennja-na-4-grudnja`, `prognoz-obmezhen-na-12-listopada`). The provider finds it in the news list `/post/novini-kompaniji`. Older archived schedules are PNG images; an image-only schedule raises `ParseError`.
- Not yet seen: a day without outages. The parser treats a dated ГПВ block saying `не застосовуватимуться` as "no outages for all sub-queues"; confirm against a real page when one appears.

Address lookup (undocumented endpoints behind `/shutdown/queue`, sent with `X-Requested-With: XMLHttpRequest`):

- `GET /settlements/?term=` → `[{id, text}]`
- `GET /streets/{settlementId}?term=` → `[{id, text}]` (empty without `term`)
- `GET /houses/{streetId}` → list of strings
- `POST /shutdown-queues` (`streetId`, `house`) → HTML listing hourly (ГПВ) sub-queues and emergency (ГАВ) queues

## Power monitoring

Pinging a user's IP is not the primary design: Telegram does not expose it, CGNAT and dynamic addresses are common, and a router on a UPS stays reachable without mains power. Instead, a device without backup power (ESP board, phone charger events) calls a per-user heartbeat URL. Missed heartbeats are reported as "probably" lost power, explicit power-off events as certain. Mass silence must be treated as a server or network fault, not sent to users.
