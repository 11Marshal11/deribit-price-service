from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from deribit_prices.domain import PriceSnapshot, Ticker
from deribit_prices.repository import SqlAlchemyPriceRepository


@pytest.mark.integration
def test_decimal_round_trip_and_exact_observation_deduplication(db_session: Session) -> None:
    repository = SqlAlchemyPriceRepository(db_session)
    original = PriceSnapshot(Ticker.BTC_USD, Decimal("91234.123456789123"), 1_000)
    assert repository.save(original) is True
    assert repository.save(original) is False
    assert repository.save(PriceSnapshot(Ticker.BTC_USD, Decimal("1"), 1_000)) is False
    db_session.commit()
    assert repository.list_all(Ticker.BTC_USD) == [original]


@pytest.mark.integration
def test_ticker_isolation_chronological_order_and_latest(db_session: Session) -> None:
    repository = SqlAlchemyPriceRepository(db_session)
    late = PriceSnapshot(Ticker.BTC_USD, Decimal("103"), 300)
    early = PriceSnapshot(Ticker.BTC_USD, Decimal("101"), 100)
    other_ticker = PriceSnapshot(Ticker.ETH_USD, Decimal("202"), 300)
    for snapshot in (late, early, other_ticker):
        assert repository.save(snapshot) is True
    assert repository.list_all(Ticker.BTC_USD) == [early, late]
    assert repository.list_all(Ticker.ETH_USD) == [other_ticker]
    assert repository.latest(Ticker.BTC_USD) == late
    assert repository.latest(Ticker.ETH_USD) == other_ticker


@pytest.mark.integration
def test_filter_includes_start_and_excludes_next_utc_midnight(db_session: Session) -> None:
    repository = SqlAlchemyPriceRepository(db_session)
    requested_date = date(2026, 11, 30)
    midnight = (requested_date - date(1970, 1, 1)).days * 86_400
    snapshots = [
        PriceSnapshot(Ticker.BTC_USD, Decimal("100"), midnight - 1),
        PriceSnapshot(Ticker.BTC_USD, Decimal("101"), midnight),
        PriceSnapshot(Ticker.BTC_USD, Decimal("102"), midnight + 86_399),
        PriceSnapshot(Ticker.BTC_USD, Decimal("103"), midnight + 86_400),
        PriceSnapshot(Ticker.ETH_USD, Decimal("201"), midnight),
    ]
    for snapshot in snapshots:
        repository.save(snapshot)
    assert repository.by_date(Ticker.BTC_USD, requested_date) == snapshots[1:3]
    assert repository.by_date(Ticker.ETH_USD, requested_date) == snapshots[4:]


@pytest.mark.integration
def test_empty_results_and_extreme_dates_are_safe(db_session: Session) -> None:
    repository = SqlAlchemyPriceRepository(db_session)
    assert repository.latest(Ticker.BTC_USD) is None
    assert repository.list_all(Ticker.BTC_USD) == []
    assert repository.by_date(Ticker.BTC_USD, date.min) == []
    assert repository.by_date(Ticker.BTC_USD, date.max) == []


@pytest.mark.integration
@pytest.mark.parametrize("price", ["0", "-1", "NaN", "Infinity", "-Infinity"])
def test_database_rejects_invalid_prices(db_session: Session, price: str) -> None:
    with pytest.raises(IntegrityError):
        db_session.execute(
            text("INSERT INTO prices (ticker, price, timestamp) VALUES ('btc_usd', :price, 1)"),
            {"price": Decimal(price)},
        )


@pytest.mark.integration
@pytest.mark.parametrize(
    "parameters",
    [{"ticker": "xrp_usd", "timestamp": 1}, {"ticker": "btc_usd", "timestamp": -1}],
)
def test_database_checks_ticker_and_timestamp(db_session: Session, parameters: dict) -> None:
    with pytest.raises(IntegrityError):
        db_session.execute(
            text("INSERT INTO prices (ticker, price, timestamp) VALUES (:ticker, 1, :timestamp)"),
            parameters,
        )
