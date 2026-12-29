"""Ticker.info must only send the requests the asked field needs."""

import threading
from unittest.mock import MagicMock

import pandas as pd
import pytest

import borsapy.ticker as ticker_module
from borsapy import Ticker


@pytest.fixture
def stock(monkeypatch):
    """A Ticker with every source faked; stock.calls counts the requests."""
    stock = Ticker("THYAO")
    stock.calls = []

    def source(name, value):
        def call(*args, **kwargs):
            stock.calls.append(name)
            return value

        return call

    days = pd.date_range("2026-01-01", periods=250, tz="Europe/Istanbul")
    history = pd.DataFrame({"High": 12.0, "Low": 8.0, "Close": 10.0}, index=days)
    metrics = {"market_cap": 1000.0, "pe_ratio": 3.2, "pb_ratio": 0.4, "free_float": 50.0}
    dividends = pd.DataFrame({"Amount": [1.0]}, index=[pd.Timestamp.now()])
    kap = MagicMock()
    kap.get_company_details = source("kap", {"sector": "ULAŞTIRMA", "website": "x"})

    stock._prices = MagicMock()
    stock._prices.get_quote = source("quote", {"symbol": "THYAO", "last": 10.0, "close": 9.0})
    stock._isyatirim = MagicMock()
    stock._isyatirim.get_company_metrics = source("metrics", metrics)
    stock._isyatirim.get_dividends = source("dividends", dividends)
    stock.history = source("history", history)
    monkeypatch.setattr(ticker_module, "get_kap_provider", lambda: kap)
    return stock


@pytest.mark.parametrize(
    "key, value, requests",
    [
        ("last", 10.0, ["quote"]),
        ("regularMarketPreviousClose", 9.0, ["quote"]),
        ("sector", "ULAŞTIRMA", ["kap"]),
        ("trailingPE", 3.2, ["history", "metrics", "quote"]),
        ("fiftyTwoWeekHigh", 12.0, ["history", "metrics", "quote"]),
        ("dividendYield", 10.0, ["dividends", "quote"]),
        ("longName", None, ["quote"]),
    ],
)
def test_a_field_only_loads_its_own_group(stock, key, value, requests):
    assert stock.info.get(key) == value
    assert sorted(stock.calls) == requests


def test_fast_info_and_info_share_their_requests(stock):
    assert stock.fast_info.market_cap == stock.info["marketCap"] == 1000.0
    assert stock.fast_info.shares == 100
    assert stock.fast_info.fifty_day_average == 10.0
    assert sorted(stock.calls) == ["history", "metrics", "quote"]


def test_todict_still_has_every_field(stock):
    everything = stock.info.todict()
    assert {"last", "marketCap", "sector", "longBusinessSummary", "dividendYield"} <= set(everything)
    assert "sector" in stock.info and "sector" in stock.info.keys()


def test_metrics_and_history_are_fetched_together(stock):
    """Each of the two only answers once the other has started."""
    both = threading.Barrier(2, timeout=5)
    history, metrics = stock.history, stock._isyatirim.get_company_metrics

    def wait_then(answer):
        def call(*args, **kwargs):
            both.wait()
            return answer(*args, **kwargs)

        return call

    stock.history = wait_then(history)
    stock._isyatirim.get_company_metrics = wait_then(metrics)
    assert (stock.info["trailingPE"], stock.info["fiftyTwoWeekLow"]) == (3.2, 8.0)


def test_a_failing_history_keeps_the_metrics(stock):
    stock.history = MagicMock(side_effect=RuntimeError("down"))
    assert stock.info["trailingPE"] == 3.2
    assert stock.info["fiftyTwoWeekHigh"] is None
