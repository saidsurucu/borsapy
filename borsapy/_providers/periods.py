"""The period strings that history() methods accept, and the dates they stand for."""

from datetime import datetime

import pandas as pd

from borsapy.exceptions import InvalidPeriodError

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


def period_start(period: str, end: datetime) -> datetime:
    """First moment of the window that ends at `end`.

    "max" reaches back ten years. An unknown period raises: a fallback window would
    answer a question that was not asked.
    """
    period = PERIOD_ALIASES.get(period, period)
    if period not in PERIODS:
        raise InvalidPeriodError(period)
    stamp = pd.Timestamp(end)
    if period == "max":
        start = stamp - PERIOD_OFFSETS["10y"]
    elif period == "ytd":
        start = stamp.normalize().replace(month=1, day=1)
    elif period in PERIOD_SESSIONS:
        start = stamp - pd.Timedelta(days=PERIOD_SESSIONS[period])
    else:
        start = stamp - PERIOD_OFFSETS[period]
    return start.to_pydatetime()
