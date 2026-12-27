"""Docker's health check for the engine: python -m exchange.engine.health

The engine is unhealthy when its trading loop stops, not when Binance is away: a restart would
not bring Binance back.
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path

from exchange.bootstrap import system_clock
from exchange.config import Settings

LONGEST_SILENCE = timedelta(minutes=2)


def is_healthy(path: Path, now: datetime) -> bool:
    try:
        return now - datetime.fromisoformat(path.read_text()) < LONGEST_SILENCE
    except OSError, ValueError:
        return False


if __name__ == "__main__":
    settings = Settings()
    sys.exit(0 if is_healthy(settings.heartbeat_file, system_clock().now()) else 1)
