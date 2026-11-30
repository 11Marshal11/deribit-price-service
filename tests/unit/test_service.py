from datetime import date
from decimal import Decimal
from unittest.mock import Mock

import pytest

from deribit_prices.domain import PriceSnapshot, Ticker
from deribit_prices.service import PriceNotFoundError, PriceReader, PriceService


def test_latest_rejects_an_absent_observation() -> None:
    repository = Mock(spec=PriceReader)
    repository.latest.return_value = None
    service = PriceService(repository)
    with pytest.raises(PriceNotFoundError, match="eth_usd"):
        service.latest(Ticker.ETH_USD)


def test_latest_returns_original_price_without_float_conversion() -> None:
    snapshot = PriceSnapshot(Ticker.BTC_USD, Decimal("91234.123456789123"), 123)
    repository = Mock(spec=PriceReader)
    repository.latest.return_value = snapshot
    assert PriceService(repository).latest(Ticker.BTC_USD) is snapshot


def test_full_history_is_not_silently_paginated() -> None:
    snapshots = [PriceSnapshot(Ticker.BTC_USD, Decimal("1.1"), index) for index in range(1_005)]
    repository = Mock(spec=PriceReader)
    repository.list_all.return_value = snapshots
    assert PriceService(repository).list_all(Ticker.BTC_USD) == snapshots


def test_date_and_ticker_are_passed_to_repository() -> None:
    repository = Mock(spec=PriceReader)
    repository.by_date.return_value = []
    assert PriceService(repository).by_date(Ticker.ETH_USD, date(2026, 11, 30)) == []
    repository.by_date.assert_called_once_with(Ticker.ETH_USD, date(2026, 11, 30))
