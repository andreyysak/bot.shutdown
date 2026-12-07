# bot.shutdown

Telegram bot for Ukrainian power outage schedules. A user picks a city and an outage sub-queue, and the bot sends the current schedule and a new one whenever it changes. The first city is Khmelnytskyi.

> **Status:** early development. The bot collects the Khmelnytskyi schedule every few minutes, stores a new version when it changes and alerts admins about source problems. In Telegram a user adds locations (city, sub-queue, name), views today's and tomorrow's schedule and manages settings. When a sub-queue's schedule is published or changes, its subscribers get a message.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- MySQL 8 or newer, installed locally (no Docker)

## Setup

### 1. Install and start MySQL

On macOS with Homebrew:

```bash
brew install mysql
brew services start mysql
```

### 2. Create the databases and user

Open a MySQL shell as an administrator (add `-p` if `root` has a password):

```bash
mysql -u root
```

Then run, replacing `<password>` with your own:

```sql
CREATE DATABASE local_shutdown_db CHARACTER SET utf8mb4;
CREATE DATABASE local_shutdown_db_test CHARACTER SET utf8mb4;

CREATE USER 'bot'@'localhost' IDENTIFIED BY '<password>';
GRANT ALL PRIVILEGES ON local_shutdown_db.* TO 'bot'@'localhost';
GRANT ALL PRIVILEGES ON local_shutdown_db_test.* TO 'bot'@'localhost';
```

### 3. Create a Telegram bot

Send `/newbot` to [@BotFather](https://t.me/BotFather) and copy the token. If you already have a bot, use its token.

### 4. Configure the environment

```bash
cp .env.example .env
```

Edit `.env`. It is ignored by git; never commit it.

| Variable | Required | Default | Description |
|---|---|---|---|
| `BOT_TOKEN` | yes | | Token from BotFather |
| `DATABASE_URL` | yes | | `mysql+asyncmy://bot:<password>@127.0.0.1:3306/local_shutdown_db` |
| `ADMIN_IDS` | no | `[]` | Telegram user IDs of admins as a JSON list, e.g. `[123456789]` |
| `DB_POOL_SIZE` | no | `2` | Database connection pool size |
| `TEST_DATABASE_URL` | for tests | | Same as `DATABASE_URL`, but for `local_shutdown_db_test`. The tests drop all its tables, so its name must end with `_test`. Without it, database tests are skipped |
| `FETCH_INTERVAL_SECONDS` | no | `300` | How often to fetch schedules |
| `ALERT_AFTER_FAILURES` | no | `3` | Failed fetches in a row before admins are alerted (parse errors alert at once) |
| `PUBLIC_BASE_URL` | no | | Public URL of the HTTP API |

Percent-encode special characters in the database password (`@` becomes `%40`, `:` becomes `%3A`, `/` becomes `%2F`, `#` becomes `%23`).

### 5. Install dependencies, migrate and run

```bash
uv sync
uv run alembic upgrade head
uv run bot
```

`alembic upgrade head` creates the tables and adds the cities with their sub-queues.

A successful start logs a JSON line with `"message": "Connection to database is successful"`, then one line per schedule check. Stop it with Ctrl+C (or SIGTERM under systemd).

If a required variable is missing or a value is invalid, the application exits with code 1 and logs the names of the affected variables.

## Development

```bash
uv run ruff check     # lint
uv run ruff format    # format
uv run mypy src       # type check
uv run pytest         # tests
```

### Database migrations

Migrations live in `migrations/versions/` and read the database URL from `DATABASE_URL`.

```bash
uv run alembic upgrade head                                          # apply all
uv run alembic downgrade -1                                          # undo the last one
uv run alembic revision --autogenerate --rev-id 0003 -m "describe"   # after changing models
```

Review every generated migration before committing it. A test (`tests/test_migrations.py`) fails if the models and migrations differ.

Reference data (cities and their sub-queues) is added by data migrations, such as `0002_seed_khmelnytskyi.py`.
