"""Celery composition root: construct the app explicitly, without a global app."""

import sys

from celery import Celery, Task
from celery.schedules import crontab
from sqlalchemy.exc import OperationalError

from deribit_prices.client import DeribitTemporaryError
from deribit_prices.collector import collect_price
from deribit_prices.domain import Ticker
from deribit_prices.settings import Settings


class CollectPriceTask(Task):
    """Fetch and persist one ticker; failure does not block the other ticker."""

    name = "prices.collect"

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._settings = settings
        self.autoretry_for = (DeribitTemporaryError, OperationalError)
        self.max_retries = 3
        self.retry_backoff = 5
        self.retry_backoff_max = 30
        self.retry_jitter = True

    def run(self, ticker: str) -> bool:
        return collect_price(Ticker(ticker), self._settings)


def create_celery(settings: Settings | None = None) -> Celery:
    """Build an independent Celery application and its two minute schedules."""
    configuration = settings if settings is not None else Settings()
    application = Celery("deribit_prices", broker=configuration.broker_url, set_as_current=False)
    application.conf.update(
        timezone="UTC",
        enable_utc=True,
        accept_content=["json"],
        task_serializer="json",
        result_serializer="json",
        task_ignore_result=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_soft_time_limit=35,
        task_time_limit=45,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        broker_transport_options={"visibility_timeout": 120},
        beat_schedule_filename=str(configuration.celery_schedule_file),
        beat_schedule={
            f"collect-{ticker.value}-every-minute": {
                "task": CollectPriceTask.name,
                "schedule": crontab(minute="*"),
                "args": (ticker.value,),
                "options": {"expires": 55},
            }
            for ticker in Ticker
        },
    )
    application.register_task(CollectPriceTask(configuration))
    return application


def main() -> None:
    """Run e.g. ``python -m deribit_prices.celery_app worker --loglevel=INFO``."""
    application = create_celery()
    try:
        application.start(argv=sys.argv[1:])
    finally:
        application.close()


if __name__ == "__main__":
    main()
