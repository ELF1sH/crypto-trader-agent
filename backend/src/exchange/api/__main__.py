"""The API process: python -m exchange.api"""

import uvicorn

from exchange.api.app import create_app
from exchange.bootstrap import build_api
from exchange.config import ApiSettings
from exchange.log_setup import set_up_logging


def main() -> None:
    settings = ApiSettings()
    set_up_logging(settings.log_level)
    uvicorn.run(
        create_app(lambda: build_api(settings)),
        host="0.0.0.0",  # noqa: S104 - Docker decides which addresses can reach it
        port=8000,
        log_config=None,
        ws_ping_interval=20,
        ws_ping_timeout=20,
    )


if __name__ == "__main__":
    main()
