"""Turkish government bond yields from doviz.com."""

from types import SimpleNamespace

import pytest

from borsapy._providers.dovizcom_tahvil import DovizcomTahvilProvider
from borsapy.exceptions import DataNotAvailableError

# The structure doviz.com served on 2026-12-29.
ROW = """
<tr data-name="{name}">
<td><a href="https://www.doviz.com/tahvil/{slug}-yillik-tahvil"><img alt="{name}"/>
<div class="currency-details"><div>{name}</div></div></a></td>
<td class="text-bold">{value}</td>
<td class="text-bold color-up">
    %{change}
</td>
</tr>"""
ROWS = [
    ("ABD 10 Yıllık Tahvil Faizi", "abd-10", "5,026", "-0,12"),
    ("Türkiye 2 Yıllık Tahvil Faizi", "tr-2", "41,590", "-0,05"),
    ("Türkiye 5 Yıllık Tahvil Faizi", "tr-5", "39,450", "0,00"),
    ("Türkiye 10 Yıllık Tahvil Faizi", "tr-10", "37,620", "0,08"),
    ("Almanya 10 Yıllık Tahvil Faizi", "almanya-10", "3,260", "0,22"),
]


def page(rows, table_id="bonds"):
    body = "".join(ROW.format(name=n, slug=s, value=v, change=c) for n, s, v, c in rows)
    head = "<thead><tr><th></th><th>Son</th><th>Değişim</th></tr></thead>"
    return f'<table id="{table_id}">{head}<tbody>{body}</tbody></table>'.encode()


@pytest.fixture
def provider(monkeypatch):
    instance = DovizcomTahvilProvider()
    monkeypatch.setattr(instance, "_cache_get", lambda key: None)
    monkeypatch.setattr(instance, "_cache_set", lambda *args: None)

    def serve(html):
        monkeypatch.setattr(instance, "_get", lambda url: SimpleNamespace(content=html))
        return instance

    return serve


def test_only_turkish_bonds_are_read(provider):
    bonds = provider(page(ROWS)).get_bond_yields()
    assert [(b["maturity"], b["yield"]) for b in bonds] == [
        ("2Y", 41.59),
        ("5Y", 39.45),
        ("10Y", 37.62),
    ]
    assert bonds[0]["change_pct"] == -0.05
    assert bonds[1]["change"] == 0
    assert bonds[2]["name"] == "Türkiye 10 Yıllık Tahvil Faizi"


def test_ten_year_yield_is_never_a_foreign_one(provider):
    assert provider(page(ROWS)).get_10y_yield() == pytest.approx(0.3762)
    assert provider(page([ROWS[0], ROWS[1]])).get_10y_yield() is None


def test_a_changed_page_is_an_error(provider):
    with pytest.raises(DataNotAvailableError):
        provider(page(ROWS, table_id="commodities")).get_bond_yields()
    with pytest.raises(DataNotAvailableError):
        provider(page([ROWS[0]])).get_bond_yields()


def test_backtest_ratios_survive_a_missing_bond_yield(monkeypatch):
    import pandas as pd

    import borsapy.bond
    from borsapy.backtest import BacktestResult

    monkeypatch.setattr(borsapy.bond, "risk_free_rate", lambda: None)
    curve = pd.Series([100.0, 104.0, 99.0, 103.0, 98.0, 107.0])
    result = SimpleNamespace(equity_curve=curve)
    assert isinstance(BacktestResult.sharpe_ratio.fget(result), float)
    assert isinstance(BacktestResult.sortino_ratio.fget(result), float)
