"""Application operations, independent of HTTP and SQLAlchemy."""

from datetime import date
from typing import Protocol

from deribit_prices.domain import PriceSnapshot, Ticker


class PriceReader(Protocol):
    def list_all(self, ticker: Ticker) -> list[PriceSnapshot]: ...

    def latest(self, ticker: Ticker) -> PriceSnapshot | None: ...

    def by_date(self, ticker: Ticker, requested_date: date) -> list[PriceSnapshot]: ...


class PriceNotFoundError(LookupError):
    pass


class PriceService:
    def __init__(self, repository: PriceReader) -> None:
        self._repository = repository

    def list_all(self, ticker: Ticker) -> list[PriceSnapshot]:
        return self._repository.list_all(ticker)

    def latest(self, ticker: Ticker) -> PriceSnapshot:
        snapshot = self._repository.latest(ticker)
        if snapshot is None:
            raise PriceNotFoundError(f"No stored prices for {ticker.value}")
        return snapshot

    def by_date(self, ticker: Ticker, requested_date: date) -> list[PriceSnapshot]:
        return self._repository.by_date(ticker, requested_date)
