"""FastAPI application factory; importing this module opens no connections."""

import logging
import re
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from deribit_prices.database import Database
from deribit_prices.domain import PriceSnapshot, Ticker
from deribit_prices.repository import SqlAlchemyPriceRepository
from deribit_prices.service import PriceNotFoundError, PriceService
from deribit_prices.settings import Settings


class PriceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticker: Ticker
    price: Decimal = Field(gt=0, description="Index price, serialized as a decimal string")
    timestamp: int = Field(ge=0, description="Observation time in UNIX seconds (UTC)")


def get_price_service(request: Request) -> Iterator[PriceService]:
    database: Database = request.app.state.database
    with database.session() as session:
        yield PriceService(SqlAlchemyPriceRepository(session))


def parse_calendar_date(value: object) -> date:
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        raise ValueError("Use a calendar date in YYYY-MM-DD format")
    return date.fromisoformat(value)


def create_app(settings: Settings | None = None) -> FastAPI:
    configuration = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        database = Database(configuration.database_url)
        application.state.database = database
        try:
            yield
        finally:
            database.dispose()

    application = FastAPI(
        title="Deribit Index Prices API",
        version="1.0.0",
        description=(
            "Stored btc_usd and eth_usd index prices. All business endpoints require "
            "the ticker query parameter. Calendar dates and timestamps use UTC."
        ),
        lifespan=lifespan,
    )

    @application.exception_handler(PriceNotFoundError)
    async def handle_not_found(request: Request, error: PriceNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(error)})

    @application.exception_handler(SQLAlchemyError)
    async def handle_database_error(request: Request, error: SQLAlchemyError) -> JSONResponse:
        logging.getLogger(__name__).error("Database operation failed", exc_info=error)
        return JSONResponse(
            status_code=503,
            content={"detail": "Database temporarily unavailable"},
        )

    @application.get(
        "/api/v1/prices",
        response_model=list[PriceResponse],
        tags=["prices"],
        summary="All stored prices for a ticker, oldest first",
        responses={503: {"description": "Database unavailable"}},
    )
    def list_prices(
        ticker: Annotated[Ticker, Query(description="Deribit index name")],
        service: Annotated[PriceService, Depends(get_price_service)],
    ) -> list[PriceSnapshot]:
        return service.list_all(ticker)

    @application.get(
        "/api/v1/prices/latest",
        response_model=PriceResponse,
        tags=["prices"],
        summary="The most recent stored price for a ticker",
        responses={
            404: {"description": "No stored prices for this ticker"},
            503: {"description": "Database unavailable"},
        },
    )
    def latest_price(
        ticker: Annotated[Ticker, Query(description="Deribit index name")],
        service: Annotated[PriceService, Depends(get_price_service)],
    ) -> PriceSnapshot:
        return service.latest(ticker)

    @application.get(
        "/api/v1/prices/by-date",
        response_model=list[PriceResponse],
        tags=["prices"],
        summary="Stored prices within one UTC calendar day, oldest first",
        responses={503: {"description": "Database unavailable"}},
    )
    def prices_by_date(
        ticker: Annotated[Ticker, Query(description="Deribit index name")],
        requested_date: Annotated[
            date,
            BeforeValidator(parse_calendar_date),
            Query(alias="date", description="UTC calendar date in YYYY-MM-DD format"),
        ],
        service: Annotated[PriceService, Depends(get_price_service)],
    ) -> list[PriceSnapshot]:
        return service.by_date(ticker, requested_date)

    return application
