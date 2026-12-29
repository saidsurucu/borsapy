"""Offline tests for the BIST price provider."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from borsapy._providers import bist_prices
from borsapy._providers.bist_prices import (
    COLUMNS,
    TZ,
    BistPriceProvider,
    reconcile,
    resample_ohlcv,
    window_start,
    yahoo_intraday,
)
from borsapy._providers.isyatirim import IsYatirimProvider
from borsapy.exceptions import (
    DataNotAvailableError,
    InvalidIntervalError,
    InvalidPeriodError,
)


def bars(closes, start="2024-01-01", volume=1000.0):
    index = pd.bdate_range(start, periods=len(closes), tz=TZ, name="Date")
    close = pd.Series(closes, index=index, dtype=float)
    return pd.DataFrame(
        {"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": volume},
        index=index,
    )


class TestReconcile:
    def test_agreeing_sources_are_left_alone(self):
        prices = bars(np.linspace(100, 120, 40))
        result = reconcile(prices, prices["Close"], [])
        pd.testing.assert_frame_equal(result, prices.round(4), check_freq=False)

    def test_rights_issue_step_is_adjusted(self):
        """HEKTS: Yahoo shows a 64% fall on a rights issue."""
        true = bars(np.full(40, 10.0))
        yahoo = true.copy()
        older = yahoo.index < yahoo.index[20]
        yahoo.loc[older, ["Open", "High", "Low", "Close"]] *= 2.5
        yahoo.loc[older, "Volume"] /= 2.5
        result = reconcile(yahoo, true["Close"], [])
        assert result["Close"].tolist() == pytest.approx([10.0] * 40)
        assert result["High"].iloc[0] == pytest.approx(10.1)
        assert result["Volume"].iloc[0] == pytest.approx(1000)

    def test_dividend_step_is_not_adjusted(self):
        prices = bars(np.full(40, 100.0))
        reference = prices["Close"].copy()
        reference.iloc[:20] *= 0.95
        result = reconcile(prices, reference, [prices.index[20]])
        assert result["Close"].tolist() == [100.0] * 40

    def test_small_step_needs_a_capital_increase(self):
        """BIMAS: a slip in the reference. SASA: Yahoo rounds a bonus issue."""
        prices = bars(np.full(40, 100.0))
        reference = prices["Close"].copy()
        reference.iloc[:20] *= 1.0125
        assert reconcile(prices, reference, [])["Close"].iloc[0] == 100.0
        increase = [prices.index[20] + pd.Timedelta(days=9)]
        assert reconcile(prices, reference, [], lambda: increase)["Close"].iloc[0] == 101.25

    def test_single_wrong_close_is_repaired(self):
        prices = bars(np.full(40, 100.0))
        reference = prices["Close"] * 0.9
        prices.iloc[25, prices.columns.get_loc("Close")] = 94.0
        assert reconcile(prices, reference, [])["Close"].iloc[25] == pytest.approx(100.0)

    def test_close_next_to_a_misplaced_step_survives(self):
        """The dividend is a day earlier in one source; the close is still right."""
        prices = bars(np.full(40, 100.0))
        reference = prices["Close"].copy()
        reference.iloc[:20] *= 0.95
        reference.iloc[18] = np.nan
        reference.iloc[21] = 95.0
        result = reconcile(prices, reference, [prices.index[20]])
        assert result["Close"].tolist() == [100.0] * 40

    def test_missing_session_is_added_with_close_only(self):
        full = bars(np.full(40, 50.0))
        result = reconcile(full.drop(full.index[10]), full["Close"], [])
        assert len(result) == 40
        assert result["Close"].iloc[10] == 50.0
        assert result[["Open", "High", "Low", "Volume"]].iloc[10].isna().all()

    def test_empty_close_is_filled(self):
        prices = bars(np.full(20, 50.0))
        reference = prices["Close"].copy()
        prices.iloc[7, prices.columns.get_loc("Close")] = np.nan
        assert reconcile(prices, reference, [])["Close"].iloc[7] == 50.0

    def test_impossible_low_is_replaced(self):
        prices = bars(np.full(20, 4.8))
        prices.iloc[5, prices.columns.get_loc("Low")] = 0.4
        assert reconcile(prices, prices["Close"], [])["Low"].iloc[5] == pytest.approx(4.8)


class TestResample:
    def test_weekly_bars_start_on_monday(self):
        df = bars(range(1, 11), start="2024-01-01")
        weekly = resample_ohlcv(df, "1wk")
        assert [str(day.date()) for day in weekly.index] == ["2024-01-01", "2024-01-08"]
        assert weekly["Close"].tolist() == [5, 10]
        assert weekly["Open"].tolist() == [1, 6]
        assert weekly["Volume"].tolist() == [5000, 5000]

    def test_monthly_bars_start_on_the_first(self):
        monthly = resample_ohlcv(bars(range(1, 31), start="2024-01-15"), "1mo")
        assert [str(day.date()) for day in monthly.index] == ["2024-01-01", "2024-02-01"]

    def test_unknown_volume_stays_unknown(self):
        df = bars([1, 2, 3], volume=np.nan)
        assert resample_ohlcv(df, "1wk")["Volume"].isna().all()

    def test_daily_is_unchanged(self):
        df = bars([1, 2, 3])
        assert resample_ohlcv(df, "1d") is df


class TestWindow:
    now = pd.Timestamp("2026-12-29 14:00", tz=TZ)

    def test_periods(self):
        assert str(window_start("1y", None, self.now).date()) == "2025-12-29"
        assert str(window_start("ytd", None, self.now).date()) == "2026-01-01"
        assert window_start("max", None, self.now) is None

    def test_unknown_period_raises(self):
        with pytest.raises(InvalidPeriodError):
            window_start("5g", None, self.now)

    def test_intraday_window_limit(self):
        with pytest.raises(DataNotAvailableError, match="last 7 days"):
            yahoo_intraday("THYAO.IS", "1mo", "1m")


class FakeIsYatirim:
    def __init__(self, closes, quote=None):
        self.closes = closes
        self.quote = quote

    def get_closes(self, symbol, start, end, sessions=None):
        if isinstance(self.closes, Exception):
            raise self.closes
        closes = self.closes[symbol] if isinstance(self.closes, dict) else self.closes
        return closes[(closes.index >= start) & (closes.index <= end)]

    def get_capital_increases(self, symbol):
        return pd.DataFrame()

    def get_realtime_quote(self, symbol):
        if self.quote is None:
            raise RuntimeError("quote service down")
        return {
            "symbol": symbol, "change": 1.0, "change_percent": 1.0, "close": 99.0,
            "bid": 0, "ask": 0, "volume": 5e6, **self.quote,
        }  # fmt: skip


def provider(monkeypatch, yahoo, isyatirim):
    def fake_history(symbol, interval="1d", dividends=False, **window):
        if isinstance(yahoo, Exception):
            raise yahoo
        return yahoo.assign(Dividends=0.0) if dividends else yahoo.copy()

    monkeypatch.setattr(bist_prices, "yahoo_history", fake_history)
    instance = BistPriceProvider.__new__(BistPriceProvider)
    instance._isyatirim = isyatirim
    return instance


class TestStockHistory:
    def test_days_without_trades_are_dropped(self, monkeypatch):
        yahoo = bars(np.full(30, 10.0))
        yahoo.iloc[12, yahoo.columns.get_loc("Volume")] = 0
        yahoo.iloc[12, [1, 2]] = 10.0
        closes = yahoo["Close"].drop(yahoo.index[12])
        df = provider(monkeypatch, yahoo, FakeIsYatirim(closes)).get_history("MEGAP", start=yahoo.index[0])
        assert len(df) == 29
        assert yahoo.index[12] not in df.index

    def test_overflowed_volume_is_unknown(self, monkeypatch):
        yahoo = bars(np.full(30, 1.4))
        yahoo.iloc[12, yahoo.columns.get_loc("Volume")] = 0
        df = provider(monkeypatch, yahoo, FakeIsYatirim(yahoo["Close"])).get_history("SASA", start=yahoo.index[0])
        assert np.isnan(df["Volume"].iloc[12])
        assert df["High"].iloc[12] == pytest.approx(1.414)

    def test_latest_session_comes_from_the_quote(self, monkeypatch):
        yahoo = bars(np.full(30, 100.0))
        yahoo.iloc[-1, yahoo.columns.get_loc("Close")] = np.nan
        quote = {
            "last": 101.0, "open": 100.0, "high": 102.0, "low": 99.5, "quantity": 777,
            "update_time": (yahoo.index[-1] + pd.Timedelta(hours=18)).to_pydatetime(),
        }  # fmt: skip
        df = provider(monkeypatch, yahoo, FakeIsYatirim(yahoo["Close"].dropna(), quote)).get_history(
            "THYAO", start=yahoo.index[0]
        )
        assert df.iloc[-1].tolist() == [100.0, 102.0, 99.5, 101.0, 777.0]

    def test_last_session_after_the_quote_was_reset(self, monkeypatch):
        """In the morning Yahoo has no close and the quote no volume, high or low."""
        yahoo = bars(np.full(30, 100.0))
        closes = yahoo["Close"].copy()
        closes.iloc[-1] = 101.0
        yahoo.iloc[-1, yahoo.columns.get_loc("Close")] = np.nan
        quote = {
            "last": 101.0, "open": 100.0, "high": None, "low": None, "quantity": 0, "volume": 0,
            "update_time": (yahoo.index[-1] + pd.Timedelta(hours=18)).to_pydatetime(),
        }  # fmt: skip
        df = provider(monkeypatch, yahoo, FakeIsYatirim(closes, quote)).get_history(
            "THYAO", start=yahoo.index[0]
        )
        assert df.index[-1] == yahoo.index[-1]
        assert df["Close"].iloc[-1] == 101.0

    def test_quote_before_the_opening_adds_no_session(self, monkeypatch):
        yahoo = bars(np.full(30, 100.0))
        quote = {
            "last": 100.0, "open": 100.0, "high": 101.0, "low": 99.0, "quantity": 777,
            "update_time": (yahoo.index[-1] + pd.Timedelta(days=1, hours=9)).to_pydatetime(),
        }  # fmt: skip
        df = provider(monkeypatch, yahoo, FakeIsYatirim(yahoo["Close"], quote)).get_history(
            "THYAO", start=yahoo.index[0]
        )
        assert len(df) == 30
        assert df.index[-1] == yahoo.index[-1]

    def test_yahoo_alone_is_used_when_isyatirim_is_down(self, monkeypatch, caplog):
        yahoo = bars(np.full(30, 10.0))
        down = FakeIsYatirim(RuntimeError("down"))
        df = provider(monkeypatch, yahoo, down).get_history("THYAO", start=yahoo.index[0])
        assert len(df) == 30
        assert "Could not check THYAO" in caplog.text

    def test_end_day_is_included(self, monkeypatch):
        yahoo = bars(np.full(30, 10.0))
        df = provider(monkeypatch, yahoo, FakeIsYatirim(yahoo["Close"])).get_history(
            "THYAO", start=datetime(2024, 1, 3), end=datetime(2024, 1, 5)
        )
        assert [day.day for day in df.index] == [3, 4, 5]

    def test_unknown_interval_raises(self, monkeypatch):
        with pytest.raises(InvalidIntervalError):
            provider(monkeypatch, bars([1]), FakeIsYatirim(None)).get_history("THYAO", interval="2h")


def test_partial_windows_are_asked_again(monkeypatch):
    """The endpoint returns two days of a month until the window is changed."""
    full = bars(np.full(60, 50.0))["Close"]
    provider = IsYatirimProvider.__new__(IsYatirimProvider)

    def fetch(symbol, start, end):
        part = full[(full.index.tz_localize(None) >= start) & (full.index.tz_localize(None) <= end)]
        return part if start.day != 1 else part.iloc[:2]

    monkeypatch.setattr(provider, "_fetch_closes", fetch)
    partial = provider.get_closes("PETKM", full.index[0], full.index[-1])
    assert len(partial) == 2
    complete = provider.get_closes("PETKM", full.index[0], full.index[-1], full.index)
    pd.testing.assert_series_equal(complete, full, check_freq=False, check_names=False)


class TestIndexHistory:
    def history(self, monkeypatch, calendar, closes, symbol="XHOLD"):
        instance = provider(monkeypatch, None, FakeIsYatirim(closes))

        def fake_history(yahoo_symbol, **window):
            if yahoo_symbol in ("XU100.IS", "THYAO.IS"):
                return calendar.copy()
            raise DataNotAvailableError("none")

        monkeypatch.setattr(bist_prices, "yahoo_history", fake_history)
        return instance.get_history(symbol, start=calendar.index[0])

    def test_close_only_index(self, monkeypatch):
        calendar = bars(np.full(30, 500.0))
        df = self.history(monkeypatch, calendar, calendar["Close"])
        assert len(df) == 30
        assert list(df.columns) == COLUMNS
        assert df[["Open", "High", "Low", "Volume"]].isna().all().all()

    def test_history_before_a_gap_is_dropped(self, monkeypatch, caplog):
        calendar = bars(np.full(60, 500.0))
        closes = calendar["Close"].drop(calendar.index[10:20])
        df = self.history(monkeypatch, calendar, closes)
        assert df.index[0] == calendar.index[20]
        assert "incomplete before" in caplog.text

    def test_only_xu100_has_volume(self, monkeypatch):
        calendar = bars(np.full(30, 500.0))
        df = self.history(monkeypatch, calendar, calendar["Close"], symbol="XU100")
        assert df["Volume"].tolist() == [1000.0] * 30


def test_quote_maps_lots_and_turnover(monkeypatch):
    quote = {
        "last": 100.0, "open": 0, "high": 0, "low": 0, "quantity": 10,
        "update_time": datetime(2026, 12, 28, 18, 10),
    }  # fmt: skip
    result = provider(monkeypatch, None, FakeIsYatirim(None, quote)).get_quote("THYAO")
    assert result["volume"] == 10
    assert result["amount"] == 5e6
    assert result["prev_close"] == 99.0
    assert result["bid"] is None
    assert result["open"] is None


@pytest.mark.parametrize(
    "last, expected", [(0, (333.5, 0, 0)), (340.17, (340.17, 6.67, 2.0))]
)
def test_before_the_first_trade_the_last_price_is_the_close(last, expected):
    """The feed resets `last` to 0 every morning; it read as a 100% fall."""
    raw = {"symbol": "THYAO", "last": last, "dayClose": 333.5}
    quote = IsYatirimProvider()._parse_quote(raw)
    assert (quote["last"], quote["change"], quote["change_percent"]) == expected


@pytest.mark.parametrize("period", ["1d", "5d"])
def test_session_periods_are_served_at_every_intraday_interval(monkeypatch, period):
    """The session window is padded for holidays; the padding must not trip the 1m limit."""
    calls = []

    def fake(symbol, interval, **kwargs):
        calls.append(kwargs)
        return pd.DataFrame({"Close": [1.0]}, index=[pd.Timestamp.now(TZ)])

    monkeypatch.setattr(bist_prices, "yahoo_history", fake)
    assert len(yahoo_intraday("THYAO.IS", period, "1m")) == 1
    assert calls == [{"period": period}]


def test_indicators_work_on_assets_that_only_have_daily_values():
    from borsapy.technical import TechnicalMixin

    class DailyOnly(TechnicalMixin):
        def history(self, period="1mo"):
            return pd.DataFrame({"Close": [float(i % 7) for i in range(60)]})

    assert 0 <= DailyOnly().rsi() <= 100
    with pytest.raises(InvalidIntervalError):
        DailyOnly().rsi(interval="1h")


def test_range_indicators_stay_empty_when_only_closes_are_published():
    from borsapy.technical import (
        calculate_adx,
        calculate_atr,
        calculate_stochastic,
        calculate_supertrend,
    )

    n = 60
    close = pd.Series([100.0 + i % 9 for i in range(n)])
    full = pd.DataFrame({"Open": close, "High": close + 1, "Low": close - 1, "Close": close})
    bare = full.copy()
    bare.loc[: n - 2, ["Open", "High", "Low"]] = np.nan  # only today has a range
    for calculate in (calculate_atr, calculate_adx, calculate_stochastic, calculate_supertrend):
        assert pd.DataFrame(calculate(bare)).iloc[-1].isna().all()
        assert pd.DataFrame(calculate(full)).iloc[-1].notna().all()


def test_year_range_is_unknown_when_ranges_are_not_published():
    from borsapy.ticker import _year_range

    history = pd.DataFrame({"High": [np.nan] * 249 + [11.0], "Low": [np.nan] * 249 + [9.0]})
    assert _year_range(history) == (None, None)
    history[["High", "Low"]] = [11.0, 9.0]
    history.loc[3, "High"] = np.nan
    assert _year_range(history) == (11.0, 9.0)


def test_index_codes_take_the_index_path_through_ticker(monkeypatch):
    import borsapy as bp

    seen = []

    def fake(self, symbol, first):
        seen.append(symbol)
        raise DataNotAvailableError("stop")

    monkeypatch.setattr(BistPriceProvider, "_index_daily", fake)
    with pytest.raises(DataNotAvailableError):
        bp.Ticker("XHOLD").history(period="1y")
    assert seen == ["XHOLD"]


def test_one_known_day_is_not_the_range_of_its_month():
    index = pd.bdate_range("2026-01-01", "2026-02-27", tz=TZ)
    df = pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": 1.5, "Volume": 1.0}, index=index)
    df.loc[df.index[:-1][df.index[:-1].month == 2], ["Open", "High", "Low"]] = np.nan
    monthly = resample_ohlcv(df, "1mo")
    assert monthly["High"].iloc[0] == 2.0
    assert monthly[["Open", "High", "Low"]].iloc[1].isna().all()
    assert monthly["Close"].notna().all()


@pytest.mark.parametrize(("turkish", "code"), [("5g", "5d"), ("1ay", "1mo"), ("6ay", "6mo")])
def test_turkish_period_codes_still_work(monkeypatch, turkish, code):
    index = pd.bdate_range(end=pd.Timestamp.now(TZ).normalize(), periods=200)
    frame = pd.DataFrame(1.0, index=index, columns=COLUMNS)
    monkeypatch.setattr(BistPriceProvider, "_stock_daily", lambda self, symbol, first: frame)
    provider = BistPriceProvider()
    assert len(provider.get_history("THYAO", turkish)) == len(provider.get_history("THYAO", code))
