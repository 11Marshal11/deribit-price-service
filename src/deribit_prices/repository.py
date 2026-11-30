"""All SQL used for storing and querying price observations."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from deribit_prices.database import PriceRecord
from deribit_prices.domain import PriceSnapshot, Ticker


class SqlAlchemyPriceRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, snapshot: PriceSnapshot) -> bool:
        """Insert once for a ticker/second, returning whether a row was added."""
        statement = (
            insert(PriceRecord)
            .values(
                ticker=snapshot.ticker.value,
                price=snapshot.price,
                timestamp=snapshot.timestamp,
            )
            .on_conflict_do_nothing(constraint="uq_prices_ticker_timestamp")
            .returning(PriceRecord.id)
        )
        return self._session.execute(statement).scalar_one_or_none() is not None

    def list_all(self, ticker: Ticker) -> list[PriceSnapshot]:
        statement = (
            select(PriceRecord)
            .where(PriceRecord.ticker == ticker.value)
            .order_by(PriceRecord.timestamp, PriceRecord.id)
        )
        return [self._to_snapshot(row) for row in self._session.scalars(statement)]

    def latest(self, ticker: Ticker) -> PriceSnapshot | None:
        statement = (
            select(PriceRecord)
            .where(PriceRecord.ticker == ticker.value)
            .order_by(PriceRecord.timestamp.desc(), PriceRecord.id.desc())
            .limit(1)
        )
        row = self._session.scalar(statement)
        return None if row is None else self._to_snapshot(row)

    def by_date(self, ticker: Ticker, requested_date: date) -> list[PriceSnapshot]:
        # Integer UTC day arithmetic also supports date.max without trying to
        # construct an out-of-range datetime for the following day.
        start_timestamp = (requested_date - date(1970, 1, 1)).days * 86_400
        end_timestamp = start_timestamp + 86_400
        statement = (
            select(PriceRecord)
            .where(
                PriceRecord.ticker == ticker.value,
                PriceRecord.timestamp >= start_timestamp,
                PriceRecord.timestamp < end_timestamp,
            )
            .order_by(PriceRecord.timestamp, PriceRecord.id)
        )
        return [self._to_snapshot(row) for row in self._session.scalars(statement)]

    @staticmethod
    def _to_snapshot(row: PriceRecord) -> PriceSnapshot:
        return PriceSnapshot(
            ticker=Ticker(row.ticker),
            price=row.price,
            timestamp=row.timestamp,
        )
