"""Symbol search across BIST stocks, indices and BtcTurk pairs.

Examples:
    >>> import borsapy as bp
    >>> bp.search("banka")                 # Search everything
    ['AKBNK', 'GARAN', ...]

    >>> bp.search("BTC", type="crypto")    # Filter by type
    ['BTCTRY', 'BTCUSDT']
"""

from __future__ import annotations

from typing import Any

SEARCH_TYPES = ("stock", "index", "crypto")


def search(
    query: str,
    type: str | None = None,
    limit: int = 50,
    full_info: bool = False,
) -> list[str] | list[dict[str, Any]]:
    """Search for symbols by code or name.

    Args:
        query: Search query (e.g., "banka", "THY", "XU", "BTC")
        type: "stock" (KAP company list), "index" (BIST indices) or
              "crypto" (BtcTurk pairs). None searches all three.
        limit: Maximum number of results
        full_info: If True, return result dicts; if False, return symbols

    Returns:
        Symbols, or dicts with symbol, description, exchange and type.

    Examples:
        >>> bp.search("THY")
        ['THYAO']
        >>> bp.search("GARAN", full_info=True)
        [{'symbol': 'GARAN', 'description': 'TÜRKİYE GARANTİ BANKASI A.Ş.',
          'exchange': 'BIST', 'type': 'stock'}]

    Raises:
        ValueError: If the query is empty or the type is unknown
    """
    query = query.strip() if query else ""
    if not query:
        raise ValueError("Search query cannot be empty")
    if type is not None and type not in SEARCH_TYPES:
        raise ValueError(f"Unknown type: {type}. Valid types: {', '.join(SEARCH_TYPES)}")

    sources = {"stock": _stocks, "index": _indices, "crypto": _crypto}
    results: list[dict[str, Any]] = []
    for name in [type] if type else SEARCH_TYPES:
        results.extend(sources[name](query))

    results = results[:limit]
    return results if full_info else [result["symbol"] for result in results]


def _result(symbol: str, description: str, exchange: str, type: str) -> dict[str, Any]:
    return {"symbol": symbol, "description": description, "exchange": exchange, "type": type}


def _stocks(query: str) -> list[dict[str, Any]]:
    from borsapy.market import search_companies

    matches = search_companies(query)
    if matches.empty:
        return []
    return [_result(row["ticker"], row["name"], "BIST", "stock") for _, row in matches.iterrows()]


def _indices(query: str) -> list[dict[str, Any]]:
    from borsapy.index import INDICES

    needle = query.casefold()
    return [
        _result(code, name, "BIST", "index")
        for code, name in INDICES.items()
        if needle in code.casefold() or needle in name.casefold()
    ]


def _crypto(query: str) -> list[dict[str, Any]]:
    from borsapy.crypto import crypto_pairs

    pairs = [*crypto_pairs("TRY"), *crypto_pairs("USDT")]
    return [_result(pair, pair, "BTCTURK", "crypto") for pair in pairs if query.upper() in pair]


def search_bist(query: str, limit: int = 50) -> list[str]:
    """Search BIST stocks.

    Examples:
        >>> bp.search_bist("banka")
        ['AKBNK', 'GARAN', ...]
    """
    return search(query, type="stock", limit=limit)


def search_crypto(query: str, limit: int = 50) -> list[str]:
    """Search BtcTurk pairs.

    Examples:
        >>> bp.search_crypto("BTC")
        ['BTCTRY', 'BTCUSDT']
    """
    return search(query, type="crypto", limit=limit)


def search_index(query: str, limit: int = 50) -> list[str]:
    """Search BIST indices.

    Examples:
        >>> bp.search_index("banka")
        ['XBANK']
    """
    return search(query, type="index", limit=limit)
