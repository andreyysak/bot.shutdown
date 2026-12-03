# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Telegram bot (Python, aiogram) for Ukrainian power outage schedules. A user picks a city and outage sub-queue; the bot sends the current schedule and a new one whenever that sub-queue changes. First city: Khmelnytskyi. Ternopil is next (the owner will provide its data source). Adding a city must stay cheap. A later phase detects actual power loss at the user's address.

The owner communicates in Ukrainian, and all bot-facing text is Ukrainian.

## Status

Tooling is set up (BS-8); the package is `src/bot/` (project name `shutdown`). Commands:

- `uv sync`: install dependencies
- `uv run bot`: run the bot (console script `bot = "bot:main"`; checks config and the database, no bot logic yet)
- `uv run ruff check` / `uv run ruff format`: lint / format
- `uv run mypy src`: type check (strict)
- `uv run pytest`: all tests; a single test: `uv run pytest tests/test_smoke.py::test_settings_require_token_and_database_url`

Copy `.env.example` to `.env` for local settings.

The backlog is in Jira project [BS](https://specter-service.atlassian.net/jira/software/projects/BS/boards/4): epics BS-1…BS-7, tasks BS-8…BS-31. Titles are numbered in implementation order, descriptions list dependencies and acceptance criteria, and label `mvp` marks the first release.

## Planned architecture

Stack: Python 3.12+, `uv`, aiogram 3, SQLAlchemy 2 async + Alembic, MySQL 8, httpx, Pillow, aiohttp (heartbeat API), pytest, ruff.

Deployment constraint: **no Docker**. The bot runs on a weak server shared with other projects, from a venv under systemd. Keep one process for the bot, scheduler and HTTP API, add no extra services (Redis, Celery), keep the database pool small, and don't change server-wide MySQL settings without checking the other projects. Local development uses a locally installed MySQL.

Package `src/bot/`:

- `providers/`: one module per data source, selected by `cities.provider_key`. Implements `ScheduleProvider.fetch()`, optionally `AddressLookup`.
- `domain/`: schedules, intervals, diffing. No aiogram or database imports.
- `db/`: models and repositories.
- `services/`: schedule refresh, notifications, power monitoring.
- `telegram/`: handlers, keyboards, texts, image cards.
- `web/`: heartbeat endpoint.

Data flow: scheduler → provider → validate → store a new version only if the normalized data changed → per-sub-queue diff → notification outbox → rate-limited Telegram sender. User requests read from the database only.

Invariants:

- A fetch or parse failure never means "no outages". Keep the last known data and alert the admin.
- Adding a city needs a provider module and a data migration, with no changes in `domain/`, `services/` or `telegram/`.
- A user can hold several subscriptions, because one building can belong to several sub-queues.
- Intervals are minutes 0–1440 in the city's timezone (`Europe/Kyiv`); timestamps are UTC.
- Notifications are deduplicated by a database key so restarts do not resend them.

## Khmelnytskyi source (observed 2026-11-30)

Schedule: `https://hoe.com.ua/page/pogodinni-vidkljuchennja`, server-rendered HTML in `div.post`.

- Date appears inside the intro sentence as `DD.MM.YYYY`.
- Lines are `<br />`-separated: `Підчерга 1.1 – 11:00-14:00; 17:00-21:00.` (en dash after the label, hyphen in ranges, `24:00` for end of day). Sub-queues 1.1–6.2.
- Forecasts for the next day are also published as separate `/post/...` pages with inconsistent slugs. Some archived schedules are images or PDFs.

Address lookup (undocumented endpoints behind `/shutdown/queue`, sent with `X-Requested-With: XMLHttpRequest`):

- `GET /settlements/?term=` → `[{id, text}]`
- `GET /streets/{settlementId}?term=` → `[{id, text}]` (empty without `term`)
- `GET /houses/{streetId}` → list of strings
- `POST /shutdown-queues` (`streetId`, `house`) → HTML listing hourly (ГПВ) sub-queues and emergency (ГАВ) queues

## Power monitoring

Pinging a user's IP is not the primary design: Telegram does not expose it, CGNAT and dynamic addresses are common, and a router on a UPS stays reachable without mains power. Instead, a device without backup power (ESP board, phone charger events) calls a per-user heartbeat URL. Missed heartbeats are reported as "probably" lost power, explicit power-off events as certain. Mass silence must be treated as a server or network fault, not sent to users.
