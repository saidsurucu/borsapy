"""Command line output."""

import json
from unittest.mock import MagicMock, PropertyMock, patch

import pandas as pd
import pytest
from typer.testing import CliRunner

import borsapy as bp
from borsapy.cli import app
from borsapy.cli.formatters import (
    create_compare_table,
    create_economic_table,
    create_quote_panel,
    create_screen_table,
    output_json,
)
from borsapy.cli.utils import console
from borsapy.exceptions import DataNotAvailableError


def run(*args):
    return CliRunner().invoke(app, list(args))


def text(renderable):
    with console.capture() as capture:
        console.print(renderable)
    return capture.get()


def ticker_property(name, value):
    return patch.object(bp.Ticker, name, new_callable=PropertyMock, return_value=value)


HOLDERS = pd.DataFrame(
    {"Percentage": [71.11, 28.89]}, index=pd.Index(["Sabancı Holding", "Diğer"], name="Holder")
)
SPLITS = pd.DataFrame(
    {"Capital": [100.0, 200.0], "RightsIssue": [0.0, 100.0], "BonusFromCapital": [50.0, 0.0],
     "BonusFromDividend": [0.0, 0.0]},
    index=pd.DatetimeIndex(["2026-09-14", None], name="Date"),
)  # fmt: skip


def test_holders_are_named():
    with ticker_property("major_holders", HOLDERS):
        assert "Sabancı Holding" in run("holders", "KORDS").output
        rows = json.loads(run("holders", "KORDS", "-o", "json").output)
    assert rows[0] == {"Holder": "Sabancı Holding", "Percentage": 71.11}


def test_undated_capital_increase():
    with ticker_property("splits", SPLITS):
        result = run("splits", "KORDS")
        rows = json.loads(run("splits", "KORDS", "-o", "json").output)
    assert result.exit_code == 0
    assert "not set yet" in result.output
    assert rows[1]["Date"] is None


def test_no_data_is_not_an_error():
    with ticker_property("dividends", pd.DataFrame()):
        result = run("dividends", "XU100")
    assert result.exit_code == 0
    assert "Error" not in result.output


def test_bank_without_cash_flow_still_shows_the_rest():
    df = pd.DataFrame({"2025": [1e9]}, index=pd.Index(["I. NAKİT"], name="Item"))
    missing = MagicMock(side_effect=DataNotAvailableError("none"))
    with (
        patch.object(bp.Ticker, "get_balance_sheet", return_value=df),
        patch.object(bp.Ticker, "get_income_stmt", return_value=df),
        patch.object(bp.Ticker, "get_cashflow", missing),
    ):
        assert "I. NAKİT" in run("financials", "AKBNK").output
        assert run("financials", "AKBNK", "--cashflow").exit_code == 1


def test_json_has_no_nan(capsys):
    output_json({"a": float("nan"), "b": [pd.NaT, pd.Series([3]).iloc[0]]})
    assert json.loads(capsys.readouterr().out) == {"a": None, "b": [None, 3]}


def test_dividend_yield_is_already_a_percentage():
    assert "4.88%" in text(create_quote_panel({"symbol": "TUPRS", "last": 351.0, "dividendYield": 4.88}))
    assert "4.88%" in text(create_compare_table([{"symbol": "TUPRS", "dividend_yield": 4.88}]))


def test_screen_criteria_have_names():
    df = pd.DataFrame({"symbol": ["AKBNK"], "name": ["Akbank"], "criteria_33": [2.18]})
    assert "Dividend Yield" in text(create_screen_table(df))


def test_economic_table():
    df = pd.DataFrame(
        [{"Date": pd.Timestamp("2026-12-29"), "Time": "10:00", "Country": "Türkiye",
          "Importance": "mid", "Event": "PMI", "Actual": None, "Forecast": float("nan"),
          "Previous": "%1"}]
    )  # fmt: skip
    output = text(create_economic_table(df))
    assert "!!" in output
    assert "None" not in output and "nan" not in output


def test_tomorrow_is_not_today():
    with patch.object(bp.EconomicCalendar, "events", return_value=pd.DataFrame()) as events:
        run("economic", "--period", "tomorrow")
    window = events.call_args.kwargs
    assert window["start"].date() == window["end"].date() > pd.Timestamp.now().date()


@pytest.mark.parametrize("period", ["today", "1w"])
def test_economic_period(period):
    with patch.object(bp.EconomicCalendar, "events", return_value=pd.DataFrame()) as events:
        run("economic", "--period", period)
    assert events.call_args.kwargs["period"] == {"today": "1d"}.get(period, period)
