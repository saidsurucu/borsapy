"""Economic calendar: the date of a row is the heading that precedes it."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest

from borsapy._providers.dovizcom_calendar import DovizcomCalendarProvider
from borsapy.cache import Cache
from borsapy.calendar import EconomicCalendar
from borsapy.exceptions import APIError, DataNotAvailableError, InvalidPeriodError


def _table(*rows):
    body = "".join(
        f'<tr><td>{time}</td><td></td><td><span class="importance {level}"></span></td>'
        f"<td>{name}</td><td>{actual}</td><td></td><td>%1,2</td></tr>"
        for time, level, name, actual in rows
    )
    return f"<div><table><tr><th>Saat</th></tr>{body}</table></div>"


def _heading(text):
    return f'<div class="text-bold mt-4">{text}</div>'


HTML = (
    '<div id="calendar-content-0">'
    + _heading("14 Aralık 2026")
    + _table(("10:00", "high", "İşsizlik Oranı", "%8,3"))
    + '</div><div id="calendar-content-3">'
    + _heading("1 Aralık 2026")
    + _table(("10:00", "low", "PMI", ""))
    + _heading("14 Aralık 2026")
    + _table(("10:00", "high", "İşsizlik Oranı", "%8,3"), ("14:30", "mid", "Rezervler", ""))
    + _heading("31 Aralık 2026")
    + _table(("10:00", "mid", "İhracat (Kasım)", ""))
    + "</div>"
)


@pytest.fixture
def provider():
    instance = DovizcomCalendarProvider()
    instance._cache = Cache()
    instance._get = MagicMock(return_value=MagicMock(json=lambda: {"calendarHTML": HTML}))
    return instance


def _month(provider, **kwargs):
    return provider.get_economic_calendar(
        start=datetime(2026, 12, 1), end=datetime(2026, 12, 31), countries=["TR"], **kwargs
    )


def test_each_row_has_the_date_of_its_own_heading(provider):
    events = [(e["date"].day, e["event"]) for e in _month(provider)]
    assert events == [
        (1, "PMI"), (14, "İşsizlik Oranı"), (14, "Rezervler"), (31, "İhracat (Kasım)"),
    ]  # fmt: skip


def test_values(provider):
    event = _month(provider)[1]
    assert (event["importance"], event["actual"], event["forecast"], event["previous"]) == (
        "high", "%8,3", None, "%1,2",
    )  # fmt: skip


def test_medium_is_mid(provider):
    assert len(_month(provider, importance="medium")) == 2
    with pytest.raises(ValueError, match="importance"):
        _month(provider, importance="huge")


def test_unknown_country_raises(provider):
    with pytest.raises(ValueError, match="XX"):
        provider.get_economic_calendar(countries=["XX"])


def test_window_outside_the_published_month_raises(provider):
    with pytest.raises(DataNotAvailableError):
        provider.get_economic_calendar(
            start=datetime(2027, 3, 1), end=datetime(2027, 3, 5), countries=["TR"]
        )


def test_changed_layout_raises(provider):
    provider._get.return_value.json = lambda: {"calendarHTML": "<table><tr><td>x</td></tr></table>"}
    with pytest.raises(APIError, match="layout"):
        _month(provider)


def test_unknown_period_raises():
    with pytest.raises(InvalidPeriodError):
        EconomicCalendar().events(period="3w")
