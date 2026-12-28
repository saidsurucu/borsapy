"""Tests for symbol search."""

import pandas as pd
import pytest

import borsapy as bp
from borsapy import crypto, market


@pytest.fixture(autouse=True)
def local_sources(monkeypatch):
    companies = pd.DataFrame(
        {
            "ticker": ["AKBNK", "GARAN"],
            "name": ["AKBANK T.A.Ş.", "TÜRKİYE GARANTİ BANKASI A.Ş."],
            "city": ["İSTANBUL", "İSTANBUL"],
        }
    )
    monkeypatch.setattr(
        market,
        "search_companies",
        lambda query: companies[
            companies["ticker"].str.contains(query.upper())
            | companies["name"].str.contains(query.upper())
        ],
    )
    pairs = {"TRY": ["BTCTRY", "ETHTRY"], "USDT": ["BTCUSDT"]}
    monkeypatch.setattr(crypto, "crypto_pairs", lambda quote="TRY": pairs[quote])


def test_search_covers_all_sources():
    assert bp.search("GARAN") == ["GARAN"]
    assert "XU100" in bp.search("XU100")
    assert bp.search("btc") == ["BTCTRY", "BTCUSDT"]


def test_type_limits_the_source():
    assert bp.search("BTC", type="stock") == []
    assert bp.search("BTC", type="crypto") == ["BTCTRY", "BTCUSDT"]


def test_full_info():
    assert bp.search("GARAN", type="stock", full_info=True) == [
        {
            "symbol": "GARAN",
            "description": "TÜRKİYE GARANTİ BANKASI A.Ş.",
            "exchange": "BIST",
            "type": "stock",
        }
    ]


def test_limit():
    assert len(bp.search("XU", type="index", limit=2)) == 2


def test_shortcuts():
    assert bp.search_bist("AKBNK") == ["AKBNK"]
    assert bp.search_crypto("ETH") == ["ETHTRY"]
    assert "XU030" in bp.search_index("XU030")


@pytest.mark.parametrize("query", ["", "   "])
def test_empty_query_raises(query):
    with pytest.raises(ValueError, match="empty"):
        bp.search(query)


@pytest.mark.parametrize("kind", ["forex", "futures"])
def test_removed_types_raise(kind):
    with pytest.raises(ValueError, match="Unknown type"):
        bp.search("USD", type=kind)


def test_no_match():
    assert bp.search("ZZZZZZ") == []
