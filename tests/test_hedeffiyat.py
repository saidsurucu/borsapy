"""Analyst targets from hedeffiyat.com.tr."""

from unittest.mock import MagicMock

import pytest

from borsapy._providers.hedeffiyat import HedeFiyatProvider
from borsapy.exceptions import APIError
from borsapy.ticker import Ticker


def _card(price, label="Al"):
    return (
        f'<div class="hedeffiyat"><p>Hedef Fiyat</p></div><div><span>{price} ₺</span></div>'
        f'<a class="btn btn-sm btn-success">{label}</a>'
    )


def _page(cards):
    return (
        "<!-- Güncel Fiyat <strong>0,00 ₺</strong> -->"
        "<div>En Yüksek Tahmin</div><div class='b'>30,00 ₺</div>"
        "<div>En Düşük Tahmin</div><div class='b'>10,00 ₺</div>"
        "<div>Ortalama Fiyat Tahmini</div><div class='b'>17,33 ₺</div>"
        "Kurum Sayısı <strong>3</strong>"
        '<label class="x">Al</label> <span class="badge bg-success">2</span>'
        '<label class="x">End. Paralel Get.</label> <span class="badge bg-secondary">1</span>'
        '<input id="senetKodTemelAnaliz">' + "".join(cards)
    )


@pytest.fixture
def provider():
    instance = HedeFiyatProvider()
    instance._cache_get = lambda key: None
    instance._get_stock_url = lambda symbol: "https://example.test"
    instance._client = MagicMock()
    # Three current targets, then two superseded ones.
    page = _page([_card(p) for p in ("12.00", "30.00", "10.00", "99.00", "98.00")])
    instance._client.get.return_value = MagicMock(text=page)
    return instance


def test_median_of_the_current_targets(provider):
    targets = provider.get_price_targets("THYAO")
    assert targets == {
        "current": None, "low": 10.0, "high": 30.0, "mean": 17.33, "median": 12.0,
        "numberOfAnalysts": 3,
    }  # fmt: skip


def test_no_median_if_the_cards_do_not_add_up(provider):
    provider._client.get.return_value.text = _page([_card("12.00"), _card("30.00"), _card("11.00")])
    assert provider.get_price_targets("THYAO")["median"] is None


def test_superseded_recommendations_are_not_counted(provider):
    assert provider.get_recommendations_summary("THYAO") == {
        "strongBuy": 0, "buy": 2, "hold": 1, "sell": 0, "strongSell": 0,
    }  # fmt: skip


def test_failure_raises(provider):
    provider._client.get.side_effect = OSError("down")
    with pytest.raises(APIError):
        provider.get_price_targets("THYAO")
    with pytest.raises(APIError):
        provider.get_recommendations_summary("THYAO")


def test_current_price_comes_from_the_quote(provider):
    ticker = Ticker("THYAO")
    ticker._hedeffiyat = provider
    ticker._enriched_info = {"last": 15.0}
    assert ticker.analyst_price_targets["current"] == 15.0
