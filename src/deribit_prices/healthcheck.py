"""Container readiness: all supervised processes, broker, API and PostgreSQL."""

import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import urlopen

from redis import Redis

from deribit_prices.settings import Settings


def check_health() -> None:
    result = subprocess.run(
        ["supervisorctl", "-c", "/app/docker/supervisord.conf", "status"],
        check=True,
        capture_output=True,
        text=True,
        timeout=4,
    )
    states = {line.split()[0]: line.split()[1] for line in result.stdout.splitlines()}
    for name in ("redis", "api", "worker", "beat"):
        if states.get(name) != "RUNNING":
            raise RuntimeError(f"Required process is not running: {name}")

    settings = Settings()
    with Redis.from_url(settings.broker_url, socket_connect_timeout=2, socket_timeout=2) as broker:
        if not broker.ping():
            raise RuntimeError("Broker did not respond to PING")

    # This endpoint executes a DB query. An empty database legitimately returns 404.
    try:
        with urlopen(
            "http://127.0.0.1:8000/api/v1/prices/latest?ticker=btc_usd", timeout=3
        ) as response:
            if response.status != 200:
                raise RuntimeError("API readiness query failed")
    except HTTPError as error:
        if error.code != 404:
            raise


def main() -> None:
    try:
        check_health()
    except Exception as error:
        # Do not print connection URLs or credentials in healthcheck logs.
        print(f"Not ready: {type(error).__name__}", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
