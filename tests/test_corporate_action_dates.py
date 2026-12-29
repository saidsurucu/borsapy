"""Corporate action dates must not depend on the timezone of the machine."""

import json
import time
from unittest.mock import MagicMock

import pytest

from borsapy._providers.isyatirim import IsYatirimProvider
from borsapy.cache import Cache
from borsapy.exceptions import APIError

# (SHHE_TARIH, Istanbul day): 23:00 UTC in winter and summer, and 00:00 UTC.
STAMPS = [
    (976834800000, "2000-12-15"),
    (935449200000, "1999-08-24"),
    (1797379200000, "2026-12-16"),
]


@pytest.fixture(params=["UTC", "Europe/Istanbul", "America/New_York"])
def machine_timezone(request, monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("time.tzset is not available on this platform")
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield request.param
    monkeypatch.undo()
    time.tzset()


def _response(kind, **fields):
    rows = [{"SHT_KODU": kind, "SHHE_TARIH": ts, **fields} for ts, _ in STAMPS]
    return {"d": json.dumps(rows)}


def _days(df):
    return sorted(d.strftime("%Y-%m-%d %H:%M") for d in df.index)


EXPECTED = sorted(f"{day} 00:00" for _, day in STAMPS)


def test_dividend_dates(machine_timezone):
    data = _response("04", SHHE_NAKIT_TM_ORAN=100.0)
    assert _days(IsYatirimProvider()._parse_dividends(data)) == EXPECTED


def test_capital_increase_dates(machine_timezone):
    data = _response("02", HSP_BOLUNME_SONRASI_SERMAYE=100.0, SHHE_BDSZ_IK_ORAN=100.0)
    assert _days(IsYatirimProvider()._parse_capital_increases(data)) == EXPECTED


def test_increase_without_a_date():
    row = {"SHT_KODU": "01", "SHHE_TARIH": -62135596800000, "HSP_BOLUNME_SONRASI_SERMAYE": 7.4e9}
    df = IsYatirimProvider()._parse_capital_increases({"d": json.dumps([row])})
    assert len(df) == 1
    assert df.index.isna().all()


def test_failed_request_is_not_an_empty_history(monkeypatch):
    provider = IsYatirimProvider()

    def fail(symbol):
        raise APIError("down")

    monkeypatch.setattr(provider, "_fetch_sermaye_data", fail)
    for method in (provider.get_dividends, provider.get_capital_increases):
        with pytest.raises(APIError):
            method("THYAO")


def test_one_request_serves_dividends_and_increases():
    provider = IsYatirimProvider()
    provider._cache = Cache()
    provider._client = MagicMock()
    provider._client.post.return_value.json.return_value = _response("04", SHHE_NAKIT_TM_ORAN=1.0)
    assert len(provider.get_dividends("THYAO")) == len(STAMPS)
    assert provider.get_capital_increases("THYAO").empty
    assert provider._client.post.call_count == 1
    provider._client.get.assert_not_called()
