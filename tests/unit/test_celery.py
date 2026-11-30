from unittest.mock import Mock

import pytest
from celery.exceptions import Retry
from celery.schedules import crontab
from sqlalchemy.exc import OperationalError

from deribit_prices.celery_app import CollectPriceTask, create_celery
from deribit_prices.client import DeribitResponseError, DeribitTemporaryError
from deribit_prices.domain import Ticker
from deribit_prices.settings import Settings


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)


def test_schedules_collect_both_tickers_every_minute(settings: Settings) -> None:
    application = create_celery(settings)
    try:
        entries = list(application.conf.beat_schedule.values())
        assert len(entries) == 2
        assert {entry["args"] for entry in entries} == {("btc_usd",), ("eth_usd",)}
        for entry in entries:
            assert entry["task"] == "prices.collect"
            assert entry["schedule"] == crontab(minute="*")
            assert entry["options"]["expires"] == 55
        assert application.conf.timezone == "UTC"
        assert application.conf.worker_prefetch_multiplier == 1
    finally:
        application.close()


def test_task_passes_ticker_and_injected_settings(monkeypatch, settings: Settings) -> None:
    collect = Mock(return_value=True)
    monkeypatch.setattr("deribit_prices.celery_app.collect_price", collect)
    task = CollectPriceTask(settings)
    assert task.run("btc_usd") is True
    collect.assert_called_once_with(Ticker.BTC_USD, settings)


def test_task_rejects_unknown_ticker(monkeypatch, settings: Settings) -> None:
    collect = Mock()
    monkeypatch.setattr("deribit_prices.celery_app.collect_price", collect)
    with pytest.raises(ValueError):
        CollectPriceTask(settings).run("doge_usd")
    collect.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        DeribitTemporaryError("temporary outage"),
        OperationalError("connect", {}, Exception("database unavailable")),
    ],
)
def test_registered_task_retries_temporary_errors(
    monkeypatch, settings: Settings, error: Exception
) -> None:
    monkeypatch.setattr(
        "deribit_prices.celery_app.collect_price",
        Mock(side_effect=error),
    )
    application = create_celery(settings)
    try:
        task = application.tasks["prices.collect"]
        retry = Mock(side_effect=Retry())
        monkeypatch.setattr(task, "retry", retry)
        with pytest.raises(Retry):
            task.run("eth_usd")
        assert retry.call_count == 1
        assert retry.call_args.kwargs["exc"] is error
        assert 0 <= retry.call_args.kwargs["countdown"] <= 5
        assert task.max_retries == 3
    finally:
        application.close()


def test_eager_task_stops_after_three_retries(monkeypatch, settings: Settings) -> None:
    collect = Mock(side_effect=DeribitTemporaryError("still unavailable"))
    monkeypatch.setattr("deribit_prices.celery_app.collect_price", collect)
    application = create_celery(settings)
    try:
        # apply() runs synchronously and never contacts a broker or sleeps.
        result = application.tasks["prices.collect"].apply(args=("btc_usd",), throw=False)
        assert result.failed()
        assert isinstance(result.result, DeribitTemporaryError)
        assert collect.call_count == 4  # One attempt, then three retries.
    finally:
        application.close()


def test_registered_task_does_not_retry_invalid_response(monkeypatch, settings: Settings) -> None:
    monkeypatch.setattr(
        "deribit_prices.celery_app.collect_price",
        Mock(side_effect=DeribitResponseError("invalid result")),
    )
    application = create_celery(settings)
    try:
        task = application.tasks["prices.collect"]
        retry = Mock()
        monkeypatch.setattr(task, "retry", retry)
        with pytest.raises(DeribitResponseError):
            task.run("eth_usd")
        retry.assert_not_called()
    finally:
        application.close()


def test_factories_do_not_share_task_instances(settings: Settings) -> None:
    first = create_celery(settings)
    second = create_celery(settings)
    try:
        assert first is not second
        assert first.tasks["prices.collect"] is not second.tasks["prices.collect"]
        assert first.conf.beat_schedule is not second.conf.beat_schedule
    finally:
        first.close()
        second.close()
