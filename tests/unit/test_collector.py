"""Collection orchestration tests using isolated boundary substitutes."""

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from deribit_prices import collector
from deribit_prices.client import DeribitTemporaryError
from deribit_prices.domain import PriceSnapshot, Ticker
from deribit_prices.settings import Settings


@pytest.fixture
def collection_boundaries(monkeypatch):
    snapshot = PriceSnapshot(Ticker.BTC_USD, Decimal("95000.25"), 1800000000)
    fetch = AsyncMock(return_value=snapshot)
    database = MagicMock()
    session = database.session.return_value.__enter__.return_value
    database_factory = MagicMock(return_value=database)
    repository = MagicMock()
    repository.save.return_value = True
    repository_factory = MagicMock(return_value=repository)
    monkeypatch.setattr(collector, "fetch_snapshot", fetch)
    monkeypatch.setattr(collector, "Database", database_factory)
    monkeypatch.setattr(collector, "SqlAlchemyPriceRepository", repository_factory)
    return snapshot, fetch, database, session, database_factory, repository


def test_collects_commits_and_disposes(collection_boundaries):
    snapshot, fetch, database, session, database_factory, repository = collection_boundaries
    settings = Settings(_env_file=None)

    assert collector.collect_price(Ticker.BTC_USD, settings) is True

    fetch.assert_awaited_once_with(Ticker.BTC_USD, settings)
    database_factory.assert_called_once_with(settings.database_url)
    repository.save.assert_called_once_with(snapshot)
    session.commit.assert_called_once_with()
    database.dispose.assert_called_once_with()


def test_http_failure_never_opens_database(collection_boundaries):
    _, fetch, database, session, database_factory, _ = collection_boundaries
    fetch.side_effect = DeribitTemporaryError("offline")

    with pytest.raises(DeribitTemporaryError, match="offline"):
        collector.collect_price(Ticker.BTC_USD, Settings(_env_file=None))

    database_factory.assert_not_called()
    session.commit.assert_not_called()
    database.dispose.assert_not_called()


def test_disposes_database_when_persistence_fails(collection_boundaries):
    _, _, database, session, _, repository = collection_boundaries
    repository.save.side_effect = RuntimeError("database write failed")

    with pytest.raises(RuntimeError, match="database write failed"):
        collector.collect_price(Ticker.BTC_USD, Settings(_env_file=None))

    session.commit.assert_not_called()
    database.dispose.assert_called_once_with()


def test_duplicate_snapshot_returns_false(collection_boundaries):
    _, _, database, session, _, repository = collection_boundaries
    repository.save.return_value = False

    assert collector.collect_price(Ticker.BTC_USD, Settings(_env_file=None)) is False

    session.commit.assert_called_once_with()
    database.dispose.assert_called_once_with()


def test_disposes_database_when_commit_fails(collection_boundaries):
    _, _, database, session, _, _ = collection_boundaries
    session.commit.side_effect = RuntimeError("commit failed")

    with pytest.raises(RuntimeError, match="commit failed"):
        collector.collect_price(Ticker.BTC_USD, Settings(_env_file=None))

    database.dispose.assert_called_once_with()
