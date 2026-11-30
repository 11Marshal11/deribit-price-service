"""PostgreSQL mapping and explicitly owned database connections."""

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Identity,
    Numeric,
    String,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class PriceRecord(Base):
    __tablename__ = "prices"
    __table_args__ = (
        CheckConstraint("ticker IN ('btc_usd', 'eth_usd')", name="ck_prices_ticker"),
        CheckConstraint("price > 0 AND price < 'Infinity'::numeric", name="ck_prices_price"),
        CheckConstraint("timestamp >= 0", name="ck_prices_timestamp"),
        # PostgreSQL creates a B-tree index for this constraint. It also serves
        # the ticker/time reads; a second identical index would be redundant.
        UniqueConstraint("ticker", "timestamp", name="uq_prices_ticker_timestamp"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    ticker: Mapped[str] = mapped_column(String(7), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(), nullable=False)
    timestamp: Mapped[int] = mapped_column(BigInteger, nullable=False)


class Database:
    """Own an engine and session factory without a process-wide singleton."""

    def __init__(self, url: str) -> None:
        self._engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_timeout=5,
            connect_args={"connect_timeout": 5},
        )
        self._session_factory = sessionmaker(self._engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Close every session; transactions are committed by the caller."""
        with self._session_factory() as session:
            try:
                yield session
            except Exception:
                session.rollback()
                raise

    def dispose(self) -> None:
        self._engine.dispose()
