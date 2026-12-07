from pydantic import Field, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
  model_config = SettingsConfigDict(
    env_file='.env', env_file_encoding='utf-8', env_ignore_empty=True, extra='ignore'
  )

  bot_token: SecretStr
  database_url: SecretStr

  admin_ids: list[int] = Field(default_factory=list)
  fetch_interval_seconds: PositiveInt = 300
  # Скільки збоїв завантаження поспіль до алерту адміну (помилки розбору алертять одразу)
  alert_after_failures: PositiveInt = 3
  public_base_url: str | None = None
  db_pool_size: PositiveInt = 2
