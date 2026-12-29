"""An unknown period must raise in every provider, not become one month."""

from datetime import datetime

import pytest

from borsapy._providers.btcturk import BtcTurkProvider
from borsapy._providers.canlidoviz import CanlidovizProvider
from borsapy._providers.dovizcom import DovizcomProvider
from borsapy._providers.periods import period_start
from borsapy.exceptions import InvalidIntervalError, InvalidPeriodError
from borsapy.fx import FX

NOW = datetime(2026, 12, 29, 9, 0)


@pytest.mark.parametrize(
    "period, day",
    [
        ("1mo", "2026-11-29"), ("1ay", "2026-11-29"), ("3ay", "2026-09-29"),
        ("2y", "2024-12-29"), ("ytd", "2026-01-01"), ("max", "2016-12-29"),
    ],
)  # fmt: skip
def test_period_start(period, day):
    assert period_start(period, NOW).strftime("%Y-%m-%d") == day


@pytest.mark.parametrize("period", ["ZZZ", "", "1 month"])
def test_unknown_period(period):
    with pytest.raises(InvalidPeriodError):
        period_start(period, NOW)


@pytest.mark.parametrize(
    "provider, asset",
    [(CanlidovizProvider, "USD"), (DovizcomProvider, "gram-altin"), (BtcTurkProvider, "BTCTRY")],
)
def test_providers_raise(provider, asset):
    with pytest.raises(InvalidPeriodError):
        provider().get_history(asset, period="ZZZ")


def test_bank_history_does_not_hide_a_bad_period():
    with pytest.raises(InvalidPeriodError):
        FX("USD").institution_history("akbank", period="ZZZ")


def test_unknown_crypto_interval():
    with pytest.raises(InvalidIntervalError):
        BtcTurkProvider().get_history("BTCTRY", interval="7m")
