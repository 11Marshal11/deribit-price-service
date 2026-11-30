"""Small, asynchronous client for the public Deribit index-price endpoint."""

import json
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import aiohttp

from deribit_prices.domain import PriceSnapshot, Ticker


class DeribitError(Exception):
    """Base exception for a failed price request."""


class DeribitTemporaryError(DeribitError):
    """A network, rate-limit, or server failure which may succeed on retry."""


class DeribitResponseError(DeribitError):
    """A permanent HTTP error or an invalid response from the exchange."""


class DeribitClient:
    """Fetch index prices using an injected, caller-owned HTTP session."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str = "https://www.deribit.com/api/v2/",
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._session = session
        self._url = f"{base_url.rstrip('/')}/public/get_index_price"
        self._clock = clock

    async def get_index_price(self, ticker: Ticker) -> PriceSnapshot:
        """Return the index price and the local UTC time at which it arrived."""
        try:
            async with self._session.get(
                self._url, params={"index_name": ticker.value}, allow_redirects=False
            ) as response:
                if response.status == 429 or response.status >= 500:
                    raise DeribitTemporaryError(f"Deribit HTTP {response.status}")
                if response.status != 200:
                    raise DeribitResponseError(f"Deribit HTTP {response.status}")
                raw_body = await response.text()
        except UnicodeError as exc:
            raise DeribitResponseError("Deribit returned invalid text encoding") from exc
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise DeribitTemporaryError("Deribit request failed") from exc

        price = self._parse_price(raw_body)
        return PriceSnapshot(ticker=ticker, price=price, timestamp=int(self._clock()))

    @staticmethod
    def _parse_price(raw_body: str) -> Decimal:
        try:
            payload: Any = json.loads(raw_body, parse_float=Decimal)
        except (ValueError, TypeError) as exc:
            raise DeribitResponseError("Deribit returned invalid JSON") from exc

        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            raise DeribitResponseError("Deribit returned an invalid JSON-RPC envelope")
        if "error" in payload:
            error = payload["error"]
            code = error.get("code") if isinstance(error, dict) else None
            if code in (10028, 10040, 10066):
                raise DeribitTemporaryError(f"Deribit temporary JSON-RPC error (code={code})")
            raise DeribitResponseError(f"Deribit JSON-RPC error (code={code})")

        result = payload.get("result")
        if not isinstance(result, dict):
            raise DeribitResponseError("Deribit response has no result object")
        raw_price = result.get("index_price")
        if isinstance(raw_price, bool) or not isinstance(raw_price, (int, Decimal)):
            raise DeribitResponseError("Deribit index_price must be a number")

        price = Decimal(raw_price)
        if not price.is_finite() or price <= 0:
            raise DeribitResponseError("Deribit index_price must be finite and positive")
        return price
