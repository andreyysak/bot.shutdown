import asyncio
import logging
import sys

from pydantic import ValidationError

from bot.config import Settings
from bot.db.engine import check_connection, create_engine
from bot.log import setup_logging

logger = logging.getLogger(__name__)


async def run(settings: Settings) -> None:
    engine = create_engine(settings)
    try:
        await check_connection(engine)
        logger.info('Connection to database is successful')
    finally:
        await engine.dispose()
        
        
def main() -> None:
    setup_logging()
    
    try:
        settings = Settings()   # pyright: ignore[reportCallIssue]
    except ValidationError as error:
        fields = ', '.join(str(e['loc'][0]).upper() for e in error.errors())
        logger.error('Помилка конфігурації, перевірте змінні: %s', fields)
        sys.exit(1)
        
    asyncio.run(run(settings))