"""Prints the description of the API, which the dashboard's types are made from.

python -m exchange.api.openapi
"""

import json
import sys

from exchange.api.app import create_app
from exchange.bootstrap import build_api
from exchange.config import ApiSettings

if __name__ == "__main__":
    # Settings are read only when the API starts, so none are needed here.
    json.dump(create_app(lambda: build_api(ApiSettings())).openapi(), sys.stdout)
