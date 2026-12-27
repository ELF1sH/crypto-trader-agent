"""Loads all available history once: python -m exchange.history_loader"""

import asyncio

from exchange.bootstrap import build_history_loader
from exchange.config import Settings
from exchange.log_setup import set_up_logging


async def main() -> None:
    settings = Settings()
    set_up_logging(settings.log_level)
    async with build_history_loader(settings) as history:
        await history.load()


if __name__ == "__main__":
    asyncio.run(main())
