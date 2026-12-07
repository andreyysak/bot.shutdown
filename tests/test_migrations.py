import asyncio

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool


async def _tables_and_queues(url: str) -> tuple[set[str], list[str]]:
  engine = create_async_engine(url, poolclass=NullPool)
  try:
    async with engine.connect() as connection:
      tables = set(await connection.run_sync(lambda sync: inspect(sync).get_table_names()))
      codes: list[str] = []
      if 'queues' in tables:
        result = await connection.execute(
          text(
            'SELECT q.code FROM queues q JOIN cities c ON c.id = q.city_id '
            "WHERE c.slug = 'khmelnytskyi' ORDER BY q.code"
          )
        )
        codes = list(result.scalars())
      return tables, codes
  finally:
    await engine.dispose()


def test_downgrade_and_upgrade_round_trip(
  alembic_config: Config, database_url: str, migrated_database: None
) -> None:
  command.downgrade(alembic_config, 'base')
  tables, _ = asyncio.run(_tables_and_queues(database_url))
  assert tables == {'alembic_version'}

  command.upgrade(alembic_config, 'head')
  tables, codes = asyncio.run(_tables_and_queues(database_url))
  assert {'cities', 'queues', 'users', 'subscriptions', 'notifications'} <= tables
  assert codes == [f'{group}.{sub}' for group in range(1, 7) for sub in (1, 2)]


def test_models_match_migrations(alembic_config: Config, migrated_database: None) -> None:
  # Падає, якщо моделі змінили, а міграцію не додали
  command.check(alembic_config)
