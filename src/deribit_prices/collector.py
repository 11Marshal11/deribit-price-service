"""Composition of HTTP collection and transactional persistence."""

import asyncio
import logging

import aiohttp

from deribit_prices.client import DeribitClient
from deribit_prices.database import Database
from deribit_prices.domain import PriceSnapshot, Ticker
from deribit_prices.repository import SqlAlchemyPriceRepository
from deribit_prices.settings import Settings


async def fetch_snapshot(ticker: Ticker, settings: Settings) -> PriceSnapshot:
    """Own the HTTP session inside the current event loop."""
    timeout = aiohttp.ClientTimeout(total=settings.http_timeout_seconds)
    async with aiohttp.ClientSession(timeout=timeout, trust_env=settings.http_trust_env) as session:
        client = DeribitClient(session, base_url=settings.deribit_base_url)
        return await client.get_index_price(ticker)


def collect_price(ticker: Ticker, settings: Settings) -> bool:
    """Collect one ticker without keeping a DB transaction open during HTTP I/O."""
    snapshot = asyncio.run(fetch_snapshot(ticker, settings))
    database = Database(settings.database_url)
    try:
        with database.session() as session:
            inserted = SqlAlchemyPriceRepository(session).save(snapshot)
            session.commit()
    finally:
        database.dispose()

    logging.getLogger(__name__).info(
        "Collected index price: ticker=%s timestamp=%s inserted=%s",
        ticker.value,
        snapshot.timestamp,
        inserted,
    )
    return inserted
