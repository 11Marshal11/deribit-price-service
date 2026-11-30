"""HTTP-level client tests against an isolated localhost exchange substitute."""

from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import MagicMock

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from deribit_prices.client import (
    DeribitClient,
    DeribitResponseError,
    DeribitTemporaryError,
)
from deribit_prices.domain import Ticker


@asynccontextmanager
async def deribit_server(body: str | bytes = "", status: int = 200):
    """Use public aiohttp APIs; no external service or HTTP internals are mocked."""
    requests = []

    async def handler(request: web.Request) -> web.Response:
        requests.append((request.method, request.path, dict(request.query)))
        return web.Response(body=body, status=status, content_type="application/json")

    application = web.Application()
    application.router.add_get("/api/v2/public/get_index_price", handler)
    async with TestServer(application) as server:
        async with aiohttp.ClientSession() as session:
            yield session, str(server.make_url("/api/v2/")), requests


@pytest.mark.asyncio
@pytest.mark.parametrize("ticker", [Ticker.BTC_USD, Ticker.ETH_USD])
async def test_fetches_requested_index_and_preserves_decimal_precision(ticker):
    body = (
        '{"jsonrpc":"2.0","result":{"index_price":12345.123456789012,'
        '"estimated_delivery_price":99999.99}}'
    )
    async with deribit_server(body) as (session, base_url, requests):
        result = await DeribitClient(session, base_url, clock=lambda: 1800000000.9).get_index_price(
            ticker
        )

    assert requests == [("GET", "/api/v2/public/get_index_price", {"index_name": ticker.value})]
    assert result.ticker is ticker
    assert result.price == Decimal("12345.123456789012")
    assert result.timestamp == 1800000000


@pytest.mark.asyncio
async def test_accepts_integer_price_and_base_url_without_trailing_slash():
    body = '{"jsonrpc":"2.0","result":{"index_price":3500}}'
    async with deribit_server(body) as (session, base_url, _):
        client = DeribitClient(session, base_url.rstrip("/"))
        assert (await client.get_index_price(Ticker.ETH_USD)).price == Decimal("3500")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 500, 502, 503])
async def test_transient_http_status_is_retryable(status):
    async with deribit_server(status=status) as (session, base_url, _):
        with pytest.raises(DeribitTemporaryError, match=str(status)):
            await DeribitClient(session, base_url).get_index_price(Ticker.BTC_USD)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [301, 400, 401, 403, 404])
async def test_permanent_http_status_is_not_retryable(status):
    async with deribit_server(status=status) as (session, base_url, _):
        with pytest.raises(DeribitResponseError, match=str(status)):
            await DeribitClient(session, base_url).get_index_price(Ticker.BTC_USD)


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [TimeoutError(), aiohttp.ClientConnectionError("disconnected")])
async def test_network_errors_are_retryable(error):
    session = MagicMock(spec=aiohttp.ClientSession)
    session.get.side_effect = error
    with pytest.raises(DeribitTemporaryError, match="request failed"):
        await DeribitClient(session).get_index_price(Ticker.BTC_USD)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "[]",
        "null",
        '{"result":{"index_price":100}}',
        '{"jsonrpc":"2.0"}',
        '{"jsonrpc":"2.0","result":null}',
        '{"jsonrpc":"2.0","result":[]}',
        '{"jsonrpc":"2.0","result":{}}',
        '{"jsonrpc":"2.0","result":{"index_price":true}}',
        '{"jsonrpc":"2.0","result":{"index_price":"123.45"}}',
        '{"jsonrpc":"2.0","result":{"index_price":null}}',
        '{"jsonrpc":"2.0","result":{"index_price":-1}}',
        '{"jsonrpc":"2.0","result":{"index_price":0}}',
        '{"jsonrpc":"2.0","result":{"index_price":NaN}}',
        '{"jsonrpc":"2.0","result":{"index_price":Infinity}}',
        '{"jsonrpc":"2.0","error":{"code":-32602,"message":"invalid params"}}',
        '{"jsonrpc":"2.0","error":null,"result":{"index_price":100}}',
    ],
)
async def test_rejects_invalid_response(body):
    async with deribit_server(body) as (session, base_url, _):
        with pytest.raises(DeribitResponseError):
            await DeribitClient(session, base_url).get_index_price(Ticker.BTC_USD)


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [10028, 10040, 10066])
async def test_transient_json_rpc_error_is_retryable(code):
    body = f'{{"jsonrpc":"2.0","error":{{"code":{code}}}}}'
    async with deribit_server(body) as (session, base_url, _):
        with pytest.raises(DeribitTemporaryError, match=str(code)):
            await DeribitClient(session, base_url).get_index_price(Ticker.BTC_USD)


@pytest.mark.asyncio
async def test_invalid_text_encoding_is_a_response_error():
    async with deribit_server(b"\xff") as (session, base_url, _):
        with pytest.raises(DeribitResponseError, match="encoding"):
            await DeribitClient(session, base_url).get_index_price(Ticker.BTC_USD)
