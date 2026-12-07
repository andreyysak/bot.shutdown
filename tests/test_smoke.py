from pathlib import Path

import pytest
from pydantic import ValidationError

import bot
from bot.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  # Тести не повинні читати справжній .env і змінні оточення розробника
  monkeypatch.chdir(tmp_path)
  for name in Settings.model_fields:
    monkeypatch.delenv(name.upper(), raising=False)


def test_settings_require_token_and_database_url() -> None:
  with pytest.raises(ValidationError) as error:
    Settings()

  assert {e['loc'][0] for e in error.value.errors()} == {'bot_token', 'database_url'}


def test_main_exits_and_names_missing_variable(
  monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  monkeypatch.setenv('DATABASE_URL', 'mysql+asyncmy://user:secret@127.0.0.1/db')

  with pytest.raises(SystemExit) as exit_info:
    bot.main()

  output = capsys.readouterr().out
  assert exit_info.value.code == 1
  assert 'BOT_TOKEN' in output
  assert 'secret' not in output


async def test_network_is_blocked_in_tests() -> None:
  import httpx

  with pytest.raises(AssertionError, match='hoe.com.ua'):
    async with httpx.AsyncClient() as client:
      await client.get('https://hoe.com.ua/')
