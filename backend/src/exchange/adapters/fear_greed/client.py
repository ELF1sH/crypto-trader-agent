"""The Fear & Greed index of alternative.me."""

from datetime import UTC, datetime

import httpx

from exchange.services.errors import SourceError
from exchange.services.ports import FearGreed


class AlternativeMeClient:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def history(self) -> list[FearGreed]:
        """All values since February 2018, in one request."""
        try:
            response = await self._http.get("/fng/", params={"limit": 0})
            response.raise_for_status()
            found = {
                day: FearGreed(day, int(row["value"]), row["value_classification"])
                for row in response.json()["data"]
                for day in [datetime.fromtimestamp(int(row["timestamp"]), UTC).date()]
            }
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
            raise SourceError(f"fear & greed: {type(error).__name__}: {error}") from error
        return list(found.values())
