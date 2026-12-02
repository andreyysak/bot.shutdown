# bot.shutdown

Telegram-бот графіків відключень електроенергії. Користувач обирає місто та підчергу, бот надсилає поточний графік і нові зміни. Перше місто — Хмельницький.

## Розробка

```
cp .env.example .env
uv sync
uv run bot
uv run ruff check
uv run mypy src
uv run pytest
```
