"""BIST quotes and price history from İş Yatırım and Yahoo Finance.

Neither source is good enough alone, and each covers what the other gets wrong:

- Yahoo has open/high/low/volume, but it leaves the latest close empty, ignores rights
  issues (HEKTS "falls" 60% in September 2024) and has a wrong close on a few days a year.
- İş Yatırım has every close, adjusted for rights issues as well, but also for dividends.
  Dividing the two therefore gives a ratio that is flat between dividend dates, so a day
  that leaves that level is a Yahoo error, and a step at a capital increase is an
  adjustment that Yahoo is missing.

Prices are adjusted for splits and rights issues, never for dividends.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from borsapy._providers.isyatirim import get_isyatirim_provider
from borsapy.exceptions import (
    APIError,
    DataNotAvailableError,
    InvalidIntervalError,
    InvalidPeriodError,
    RateLimitError,
)

logger = logging.getLogger(__name__)

TZ = "Europe/Istanbul"
OHLC = ["Open", "High", "Low", "Close"]
COLUMNS = [*OHLC, "Volume"]

# Yahoo's own limits, in days back from now.
INTRADAY_LIMIT_DAYS = {"1m": 7, "5m": 59, "15m": 59, "30m": 59, "1h": 729, "4h": 729}
RESAMPLE_RULES = {"1wk": "W-MON", "1w": "W-MON", "1mo": "MS"}
PERIOD_OFFSETS = {
    "1mo": pd.DateOffset(months=1),
    "3mo": pd.DateOffset(months=3),
    "6mo": pd.DateOffset(months=6),
    "1y": pd.DateOffset(years=1),
    "2y": pd.DateOffset(years=2),
    "5y": pd.DateOffset(years=5),
    "10y": pd.DateOffset(years=10),
}
PERIOD_SESSIONS = {"1d": 1, "5d": 5}
PERIODS = {*PERIOD_SESSIONS, *PERIOD_OFFSETS, "ytd", "max"}
# The Turkish codes from earlier versions.
PERIOD_ALIASES = {"1g": "1d", "5g": "5d", "1ay": "1mo", "3ay": "3mo", "6ay": "6mo"}

# Extra days fetched before the requested window, so that its first rows are checked too.
_PADDING = pd.Timedelta(days=30)
# Borsa Istanbul cancelled the trades of this session after the earthquake.
_CANCELLED_SESSIONS = pd.DatetimeIndex(["2023-02-08"], tz=TZ)
# A step larger than this is a missing adjustment even if no capital increase is on record.
_LARGE_STEP = 1.15
# Longest run of missing sessions that is still treated as one continuous index series.
_MAX_GAP_SESSIONS = 3


def yahoo_history(
    yahoo_symbol: str,
    interval: str = "1d",
    period: str | None = None,
    start: datetime | pd.Timestamp | None = None,
    end: datetime | pd.Timestamp | None = None,
    dividends: bool = False,
) -> pd.DataFrame:
    """Fetch OHLCV from Yahoo Finance, split-adjusted, in Istanbul time.

    With dividends=True the result has an extra Dividends column.
    """
    import yfinance as yf
    from yfinance.exceptions import YFPricesMissingError, YFRateLimitError

    window = {"period": period} if start is None else {"start": start, "end": end}
    try:
        df = yf.Ticker(yahoo_symbol).history(
            interval=interval, auto_adjust=False, actions=dividends, raise_errors=True, **window
        )
    except YFRateLimitError as e:
        raise RateLimitError() from e
    except YFPricesMissingError as e:
        raise DataNotAvailableError(f"No price data for {yahoo_symbol}: {e}") from e
    except Exception as e:
        raise APIError(f"Failed to fetch prices for {yahoo_symbol}: {e}") from e

    if df.empty:
        raise DataNotAvailableError(f"No price data for {yahoo_symbol}")
    # Yahoo sends 32-bit floats: 1.2799999713897705 is 1.28.
    columns = [*COLUMNS, "Dividends"] if dividends else COLUMNS
    df = df[columns].astype(float).round(4)
    df.index = df.index.tz_convert(TZ).rename("Date")
    return df[~df.index.duplicated(keep="last")].sort_index()


def yahoo_intraday(
    yahoo_symbol: str,
    period: str,
    interval: str,
    start: datetime | None = None,
    end: datetime | None = None,
) -> pd.DataFrame:
    """Fetch intraday bars, refusing windows that Yahoo does not keep."""
    period = PERIOD_ALIASES.get(period, period)
    limit = INTRADAY_LIMIT_DAYS[interval]
    now = pd.Timestamp.now(TZ)
    first = window_start(period, start, now)
    by_session = start is None and period in PERIOD_SESSIONS
    if not by_session and (first is None or (now - first).days > limit):
        raise DataNotAvailableError(
            f"{interval} bars are only available for the last {limit} days. "
            f"Use a shorter period or a longer interval."
        )
    if by_session:
        df = yahoo_history(yahoo_symbol, interval, period=period)
    else:
        df = yahoo_history(yahoo_symbol, interval, start=first, end=_day_after(end or now))
    df = df.dropna(subset=["Close"])
    if "Volume" in df.columns and not df["Volume"].any():
        # Yahoo sends zeros for indices and currencies, which have no volume.
        df["Volume"] = np.nan
    return df


def window_start(
    period: str, start: datetime | None, now: pd.Timestamp
) -> pd.Timestamp | None:
    """First day of the window, or None for "max"."""
    if start is not None:
        stamp = pd.Timestamp(start)
        return stamp.tz_localize(TZ) if stamp.tzinfo is None else stamp.tz_convert(TZ)
    if period not in PERIODS:
        raise InvalidPeriodError(period)
    today = now.normalize()
    if period == "max":
        return None
    if period == "ytd":
        return today.replace(month=1, day=1)
    if period in PERIOD_SESSIONS:
        # Wide enough for the longest holiday; the caller then keeps the last sessions.
        return today - pd.Timedelta(days=PERIOD_SESSIONS[period] + 14)
    return today - PERIOD_OFFSETS[period]


def resample_ohlcv(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """Aggregate daily bars into weekly (Monday-dated) or monthly bars."""
    rule = RESAMPLE_RULES.get(interval)
    if rule is None or df.empty:
        return df
    how = {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
    result = df.resample(rule, label="left", closed="left").agg(
        {column: how[column] for column in OHLC if column in df.columns}
    )
    # One known day must not stand in for the range of a whole week or month.
    for column in OHLC[:3]:
        if column in df.columns:
            known = df[column].notna().resample(rule, label="left", closed="left").mean()
            result[column] = result[column].where(known > 0.5)
    if "Volume" in df.columns:
        result["Volume"] = df["Volume"].resample(rule, label="left", closed="left").sum(min_count=1)
    return result.dropna(subset=["Close"])


def reconcile(
    prices: pd.DataFrame,
    reference: pd.Series,
    dividend_dates: list[pd.Timestamp],
    capital_dates: Callable[[], list[pd.Timestamp]] = list,
) -> pd.DataFrame:
    """Correct Yahoo's daily bars with İş Yatırım's closes.

    Args:
        prices: Yahoo bars.
        reference: İş Yatırım closes, adjusted for splits, rights issues and dividends.
        dividend_dates: Known ex-dividend dates.
        capital_dates: Returns the registration dates of capital increases, which can be
            days after the price adjustment. Called only if there is a step to explain.
    """
    if reference.empty:
        return prices
    # Sessions that Yahoo skipped. Only their close is known.
    missing = reference.index[
        (reference.index > prices.index[0]) & (reference.index < prices.index[-1])
    ].difference(prices.index)
    prices = prices.reindex(prices.index.union(missing)).rename_axis("Date")
    reference = reference.reindex(prices.index)

    level = _level(reference / prices["Close"])
    if level.isna().all():
        return prices

    def near(date: pd.Timestamp, events: list[pd.Timestamp], days: int) -> bool:
        return any(abs((date - event).days) <= days for event in events)

    steps = level / level.shift()
    dates = [
        date
        for date in steps.index[(steps - 1).abs() > 0.003]
        if not near(date, dividend_dates, days=5)
    ]
    increases = capital_dates() if dates else []
    for date in dates:
        step = steps[date]
        large = max(step, 1 / step) > _LARGE_STEP
        if not large and not near(date, increases, days=15):
            # A dividend that is not on record, or a slip in the reference itself.
            continue
        older = prices.index < date
        prices.loc[older, OHLC] /= step
        prices.loc[older, "Volume"] *= step
        level[older] *= step

    expected = reference / level
    # İş Yatırım rounds to three decimals, which is coarse for prices below 1 TL.
    tolerance = 0.0015 + 0.001 / reference
    # The median can place a step a few days off, so a close that fits the level on either
    # side of a nearby step is right.
    nearby = pd.concat([level.shift(days) for days in range(-3, 4)], axis=1)
    error = nearby.rdiv(reference, axis=0).rdiv(prices["Close"], axis=0).sub(1).abs().min(axis=1)
    wrong = (error > tolerance) | prices["Close"].isna()
    wrong &= expected.notna()
    prices.loc[wrong, "Close"] = expected[wrong]
    return _clean_range(prices).round(4)


def _level(ratio: pd.Series) -> pd.Series:
    """The ratio without its outliers: a step stays a step, a bad day disappears."""
    known = ratio.dropna()
    level = known.rolling(11, center=True, min_periods=1).median()
    return level.reindex(ratio.index).ffill().bfill()


def _clean_range(prices: pd.DataFrame) -> pd.DataFrame:
    """Keep high and low consistent with the open and close.

    A daily price limit applies on BIST, so a low or high further than 25% from both open
    and close is a data error (ISCTR has a low of 0.40 on a day it traded near 4.80).
    """
    body = prices[["Open", "Close"]]
    top, bottom = body.max(axis=1), body.min(axis=1)
    high = prices["High"].mask(prices["High"] > top * 1.25, top)
    low = prices["Low"].mask(prices["Low"] < bottom * 0.75, bottom)
    prices["High"] = high.where(high.isna() | (high >= top), top)
    prices["Low"] = low.where(low.isna() | (low <= bottom), bottom)
    return prices


def _day_after(date: datetime | pd.Timestamp) -> pd.Timestamp:
    """Exclusive end of a window that includes the given day."""
    stamp = pd.Timestamp(date)
    stamp = stamp.tz_localize(TZ) if stamp.tzinfo is None else stamp.tz_convert(TZ)
    return stamp.normalize() + pd.Timedelta(days=1)


class BistPriceProvider:
    """Quotes and OHLCV history for BIST stocks and indices."""

    def __init__(self):
        self._isyatirim = get_isyatirim_provider()

    def get_quote(self, symbol: str) -> dict[str, Any]:
        """Get the current quote of a stock or index from İş Yatırım."""
        raw = self._isyatirim.get_realtime_quote(symbol)
        updated = pd.Timestamp(raw["update_time"])
        updated = updated.tz_localize(TZ) if updated.tzinfo is None else updated.tz_convert(TZ)
        return {
            "symbol": raw["symbol"],
            "exchange": "BIST",
            "currency": "TRY",
            "last": raw["last"],
            "change": raw["change"],
            "change_percent": raw["change_percent"],
            "open": raw["open"] or None,
            "high": raw["high"] or None,
            "low": raw["low"] or None,
            "close": raw["close"],
            "prev_close": raw["close"],
            "volume": raw["quantity"],  # lots
            "amount": raw["volume"],  # TL
            "bid": raw["bid"] or None,
            "ask": raw["ask"] or None,
            "update_time": updated.to_pydatetime(),
            "timestamp": int(updated.timestamp()),
        }

    def get_history(
        self,
        symbol: str,
        period: str = "1mo",
        interval: str = "1d",
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        """
        Get OHLCV history.

        Daily and longer bars are stamped at midnight Istanbul time. For indices, open,
        high and low are NaN on days where only the close is published, and volume is
        only available for XU100.
        """
        symbol = symbol.upper().replace(".IS", "").replace(".E", "")
        period = PERIOD_ALIASES.get(period, period)
        if interval in INTRADAY_LIMIT_DAYS:
            return yahoo_intraday(f"{symbol}.IS", period, interval, start, end)
        if interval != "1d" and interval not in RESAMPLE_RULES:
            raise InvalidIntervalError(interval)

        first = window_start(period, start, pd.Timestamp.now(TZ))
        # Every BIST index code starts with X, and no stock code does.
        load = self._index_daily if symbol.startswith("X") else self._stock_daily
        df = load(symbol, first)

        if first is not None:
            df = df[df.index >= first.normalize()]
        if end is not None:
            df = df[df.index < _day_after(end)]
        if start is None and period in PERIOD_SESSIONS:
            df = df.tail(PERIOD_SESSIONS[period])
        if df.empty:
            raise DataNotAvailableError(f"No price data for {symbol} in the requested window")
        return resample_ohlcv(df, interval)

    def _stock_daily(self, symbol: str, first: pd.Timestamp | None) -> pd.DataFrame:
        df = self._yahoo_daily(symbol, first, dividends=True)
        paid = list(df.index[df["Dividends"] > 0])
        df = df[COLUMNS]
        # Zero volume means no trades if the price did not move; Yahoo repeats the last one.
        # With a price range it is an overflow: SASA trades over two billion shares a day.
        traded = df[(df["Volume"] > 0) | (df["High"] > df["Low"])].copy()
        traded["Volume"] = traded["Volume"].where(traded["Volume"] > 0)
        if traded.empty:
            raise DataNotAvailableError(f"No trades for {symbol} in the requested window")
        df = self._add_latest_session(traded, symbol)

        try:
            # The endpoint's last point is an intraday price, so leave the last session out.
            closes = self._isyatirim.get_closes(symbol, df.index[0], df.index[-1], df.index)
            closes = closes[closes.index < df.index[-1]]
        except Exception as e:
            logger.warning("Could not check %s prices against İş Yatırım: %s", symbol, e)
        else:
            df = reconcile(df, closes, paid, lambda: self._capital_dates(symbol))
        df = df[~df.index.isin(_CANCELLED_SESSIONS)]
        return df.dropna(subset=["Close"])

    def _index_daily(self, symbol: str, first: pd.Timestamp | None) -> pd.DataFrame:
        try:
            df = self._yahoo_daily(symbol, first)
        except DataNotAvailableError:
            df = pd.DataFrame(columns=COLUMNS, dtype=float, index=pd.DatetimeIndex([], tz=TZ))
        if symbol != "XU100":
            # Yahoo reports XU030 and XBANK in thousands of lots, and others as zero.
            df["Volume"] = float("nan")

        now = pd.Timestamp.now(TZ)
        since = (first - _PADDING) if first is not None else pd.Timestamp("2000-01-01", tz=TZ)
        sessions = self._sessions(first)
        closes = self._isyatirim.get_closes(symbol, since, now, sessions)
        df = df.reindex(df.index.union(closes.index)).rename_axis("Date")
        df["Close"] = closes.reindex(df.index).fillna(df["Close"])
        df = _clean_range(df)
        df = df[~df.index.isin(_CANCELLED_SESSIONS)]
        df = self._add_latest_session(df, symbol, with_volume=symbol == "XU100")
        df = df.dropna(subset=["Close"])
        if df.empty:
            raise DataNotAvailableError(f"No price data for index {symbol}")
        return self._after_last_gap(df, symbol, sessions)

    def _sessions(self, first: pd.Timestamp | None) -> pd.DatetimeIndex:
        """Trading days. Each symbol misses a few days, but not the same ones."""
        days = self._yahoo_daily("XU100", first).index
        days = days.union(self._yahoo_daily("THYAO", first).index)
        return days.difference(_CANCELLED_SESSIONS)

    def _yahoo_daily(
        self, symbol: str, first: pd.Timestamp | None, dividends: bool = False
    ) -> pd.DataFrame:
        if first is None:
            return yahoo_history(f"{symbol}.IS", period="max", dividends=dividends)
        return yahoo_history(
            f"{symbol}.IS",
            start=first.normalize() - _PADDING,
            end=_day_after(pd.Timestamp.now(TZ)),
            dividends=dividends,
        )

    def _add_latest_session(
        self, df: pd.DataFrame, symbol: str, with_volume: bool = True
    ) -> pd.DataFrame:
        """Write the current session from the quote; Yahoo leaves its close empty."""
        try:
            quote = self.get_quote(symbol)
        except Exception as e:
            logger.warning("Could not get the latest %s session: %s", symbol, e)
            return df
        if not (quote["volume"] and quote["open"]):
            return df
        day = pd.Timestamp(quote["update_time"]).normalize()
        if len(df):
            last = df.iloc[-1]
            same = all(abs(quote[k.lower()] / last[k] - 1) < 0.001 for k in ("Open", "High", "Low"))
            if same:
                # Before the opening the quote still describes the previous session.
                day = df.index[-1]
            elif day < df.index[-1]:
                return df
        volume = float(quote["volume"]) if with_volume else float("nan")
        row = [quote["open"], quote["high"], quote["low"], quote["last"], volume]
        df = df.copy()
        df.loc[day, COLUMNS] = row
        return df

    def _capital_dates(self, symbol: str) -> list[pd.Timestamp]:
        increases = self._isyatirim.get_capital_increases(symbol)
        return [pd.Timestamp(date).tz_localize(TZ) for date in increases.index]

    def _after_last_gap(
        self, df: pd.DataFrame, symbol: str, sessions: pd.DatetimeIndex
    ) -> pd.DataFrame:
        """Drop everything before a hole in the series instead of hiding the hole.

        İş Yatırım publishes only scattered days of the older history of most sub-indices.
        """
        sessions = sessions[(sessions >= df.index[0]) & (sessions <= df.index[-1])]
        missing = pd.Series(~sessions.isin(df.index), index=sessions)
        run = missing.groupby((~missing).cumsum()).cumsum()
        gaps = run.index[run > _MAX_GAP_SESSIONS]
        if len(gaps) == 0:
            return df
        kept = df[df.index > gaps[-1]]
        logger.warning(
            "%s history is incomplete before %s; returning the continuous part only",
            symbol,
            kept.index[0].date(),
        )
        return kept


_provider: BistPriceProvider | None = None


def get_bist_price_provider() -> BistPriceProvider:
    """Get the singleton provider."""
    global _provider
    if _provider is None:
        _provider = BistPriceProvider()
    return _provider
