from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from deribit_prices import api
from deribit_prices.api import create_app, get_price_service
from deribit_prices.domain import PriceSnapshot, Ticker
from deribit_prices.service import PriceNotFoundError, PriceService
from deribit_prices.settings import Settings


@pytest.fixture
def service() -> Mock:
    return Mock(spec=PriceService)


@pytest.fixture
def client(service: Mock, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(api, "Database", Mock())
    application = create_app(Settings(_env_file=None))
    application.dependency_overrides[get_price_service] = lambda: service
    with TestClient(application) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("path", "parameters"),
    [
        ("/api/v1/prices", {}),
        ("/api/v1/prices/latest", {}),
        ("/api/v1/prices/by-date", {"date": "2026-11-30"}),
    ],
)
def test_ticker_is_required(client: TestClient, path: str, parameters: dict) -> None:
    response = client.get(path, params=parameters)
    assert response.status_code == 422
    assert any(error["loc"] == ["query", "ticker"] for error in response.json()["detail"])


@pytest.mark.parametrize("ticker", ["BTC_USD", "btc", "", "xrp_usd"])
@pytest.mark.parametrize(
    "path", ["/api/v1/prices", "/api/v1/prices/latest", "/api/v1/prices/by-date"]
)
def test_ticker_is_validated(client: TestClient, path: str, ticker: str) -> None:
    response = client.get(path, params={"ticker": ticker, "date": "2026-11-30"})
    assert response.status_code == 422


def test_all_prices_preserves_decimal_and_unix_seconds(client: TestClient, service: Mock) -> None:
    service.list_all.return_value = [
        PriceSnapshot(Ticker.BTC_USD, Decimal("91234.123456789123"), 1_796_083_200),
        PriceSnapshot(Ticker.BTC_USD, Decimal("91235.1"), 1_796_083_260),
    ]
    response = client.get("/api/v1/prices", params={"ticker": "btc_usd"})
    assert response.status_code == 200
    assert response.json() == [
        {"ticker": "btc_usd", "price": "91234.123456789123", "timestamp": 1_796_083_200},
        {"ticker": "btc_usd", "price": "91235.1", "timestamp": 1_796_083_260},
    ]
    service.list_all.assert_called_once_with(Ticker.BTC_USD)


def test_latest_price(client: TestClient, service: Mock) -> None:
    service.latest.return_value = PriceSnapshot(Ticker.ETH_USD, Decimal("3500.12"), 123)
    response = client.get("/api/v1/prices/latest", params={"ticker": "eth_usd"})
    assert response.status_code == 200
    assert response.json() == {"ticker": "eth_usd", "price": "3500.12", "timestamp": 123}


def test_missing_latest_is_404(client: TestClient, service: Mock) -> None:
    service.latest.side_effect = PriceNotFoundError("No stored prices for eth_usd")
    response = client.get("/api/v1/prices/latest", params={"ticker": "eth_usd"})
    assert response.status_code == 404
    assert response.json() == {"detail": "No stored prices for eth_usd"}


@pytest.mark.parametrize("path", ["/api/v1/prices", "/api/v1/prices/by-date"])
def test_empty_history_is_an_empty_list(client: TestClient, service: Mock, path: str) -> None:
    service.list_all.return_value = []
    service.by_date.return_value = []
    response = client.get(path, params={"ticker": "btc_usd", "date": "2026-11-30"})
    assert response.status_code == 200
    assert response.json() == []


def test_date_is_parsed_as_calendar_date(client: TestClient, service: Mock) -> None:
    service.by_date.return_value = []
    response = client.get(
        "/api/v1/prices/by-date", params={"ticker": "btc_usd", "date": "2026-11-30"}
    )
    assert response.status_code == 200
    service.by_date.assert_called_once_with(Ticker.BTC_USD, date(2026, 11, 30))


@pytest.mark.parametrize(
    "invalid_date",
    ["2026-02-30", "20261130", "1795996800", "2026-11-30T00:00:00Z", "2026-2-1", "bad", ""],
)
def test_invalid_date_is_422(client: TestClient, invalid_date: str) -> None:
    response = client.get(
        "/api/v1/prices/by-date", params={"ticker": "btc_usd", "date": invalid_date}
    )
    assert response.status_code == 422


def test_date_is_required(client: TestClient) -> None:
    response = client.get("/api/v1/prices/by-date", params={"ticker": "btc_usd"})
    assert response.status_code == 422


def test_maximum_calendar_date_is_accepted(client: TestClient, service: Mock) -> None:
    service.by_date.return_value = []
    response = client.get(
        "/api/v1/prices/by-date", params={"ticker": "btc_usd", "date": "9999-12-31"}
    )
    assert response.status_code == 200
    service.by_date.assert_called_once_with(Ticker.BTC_USD, date.max)


@pytest.mark.parametrize(
    "path", ["/api/v1/prices", "/api/v1/prices/latest", "/api/v1/prices/by-date"]
)
def test_business_methods_are_get_only(client: TestClient, path: str) -> None:
    response = client.post(path, params={"ticker": "btc_usd", "date": "2026-11-30"})
    assert response.status_code == 405


def test_database_error_is_503_without_internal_details(client: TestClient, service: Mock) -> None:
    service.latest.side_effect = OperationalError(
        "SELECT secret", {}, RuntimeError("password=do-not-expose")
    )
    response = client.get("/api/v1/prices/latest", params={"ticker": "btc_usd"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Database temporarily unavailable"}
    assert "do-not-expose" not in response.text


def test_openapi_documents_three_get_methods_and_required_query_ticker(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {"/api/v1/prices", "/api/v1/prices/latest", "/api/v1/prices/by-date"}
    for operations in paths.values():
        assert set(operations) == {"get"}
        ticker = next(item for item in operations["get"]["parameters"] if item["name"] == "ticker")
        assert ticker["in"] == "query"
        assert ticker["required"] is True


def test_application_owns_and_disposes_its_database(monkeypatch: pytest.MonkeyPatch) -> None:
    database_type = Mock()
    monkeypatch.setattr(api, "Database", database_type)
    application = create_app(Settings(_env_file=None))
    database_type.assert_not_called()
    with TestClient(application):
        database_type.assert_called_once()
        assert application.state.database is database_type.return_value
        database_type.return_value.dispose.assert_not_called()
    database_type.return_value.dispose.assert_called_once_with()
