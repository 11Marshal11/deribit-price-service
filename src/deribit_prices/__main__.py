"""Optional one-off collection command, useful before the first scheduled run."""

import argparse
import logging

from deribit_prices.collector import collect_price
from deribit_prices.domain import Ticker
from deribit_prices.settings import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Deribit price collection utilities")
    commands = parser.add_subparsers(dest="command", required=True)
    collect_command = commands.add_parser("collect", help="Collect current index prices once")
    collect_command.add_argument("--ticker", choices=[ticker.value for ticker in Ticker])
    arguments = parser.parse_args()
    settings = Settings()
    logging.basicConfig(level=settings.log_level, format="%(levelname)s %(name)s: %(message)s")
    tickers = [Ticker(arguments.ticker)] if arguments.ticker else list(Ticker)
    for ticker in tickers:
        inserted = collect_price(ticker, settings)
        logging.getLogger(__name__).info("%s saved=%s", ticker.value, inserted)


if __name__ == "__main__":
    main()
