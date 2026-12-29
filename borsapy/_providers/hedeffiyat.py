"""HedeFiyat provider for analyst price targets."""

import re
from statistics import median

from borsapy._providers.base import BaseProvider
from borsapy.exceptions import APIError


class HedeFiyatProvider(BaseProvider):
    """
    Provider for analyst price targets from hedeffiyat.com.tr.

    HedeFiyat aggregates analyst price targets from 30+ Turkish
    financial institutions.
    """

    BASE_URL = "https://www.hedeffiyat.com.tr"
    SEARCH_URL = "https://www.hedeffiyat.com.tr/arama"
    CACHE_DURATION = 86400  # 24 hours

    _RECOMMENDATIONS = {
        "güçlü al": "strongBuy",
        "al": "buy",
        "endeks üstü get.": "buy",
        "endeks üstü getiri": "buy",
        "tut": "hold",
        "nötr": "hold",
        "end. paralel get.": "hold",
        "endekse paralel": "hold",
        "sat": "sell",
        "endeks altı get.": "sell",
        "endeks altı getiri": "sell",
        "güçlü sat": "strongSell",
    }
    _COLORS = {"success": "buy", "secondary": "hold", "warning": "hold", "primary": "hold", "danger": "sell"}

    def __init__(self):
        super().__init__()
        self._url_cache: dict[str, str] = {}

    def get_price_targets(self, symbol: str) -> dict[str, float | int | None]:
        """
        Get analyst price targets for a stock.

        Args:
            symbol: Stock symbol (e.g., "THYAO").

        Returns:
            Dictionary with:
            - current: Always None, the site does not publish it
            - low: Lowest analyst target
            - high: Highest analyst target
            - mean: Average target
            - median: Median target, None if the page does not list every current target
            - numberOfAnalysts: Number of analysts
        """
        symbol = symbol.upper().replace(".IS", "").replace(".E", "")

        # Check cache
        cache_key = f"hedeffiyat_{symbol}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        result = {
            "current": None,
            "low": None,
            "high": None,
            "mean": None,
            "median": None,
            "numberOfAnalysts": None,
        }

        try:
            # Get stock page URL
            page_url = self._get_stock_url(symbol)
            if not page_url:
                return result

            # Fetch stock page
            headers = {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
                "Upgrade-Insecure-Requests": "1",
            }
            response = self._client.get(page_url, headers=headers, timeout=15)
            # Server may return non-200 status but still serve content
            html = response.text
            if not html:
                return result

            # Parse price data from HTML
            result = self._parse_price_targets(html)

            # Cache the result
            if result.get("numberOfAnalysts"):
                self._cache_set(cache_key, result, self.CACHE_DURATION)

            return result

        except Exception as e:
            raise APIError(f"Failed to fetch analyst data for {symbol}: {e}") from e

    def get_recommendations_summary(self, symbol: str) -> dict[str, int]:
        """
        Get analyst recommendation summary (buy/hold/sell counts).

        Reads the current recommendations, one per institution, from hedeffiyat.com.tr
        and groups them into strongBuy, buy, hold, sell, strongSell counts.

        Recommendation mapping:
        - strongBuy: "Güçlü Al"
        - buy: "Al", "Endeks Üstü Getiri", "Endeks Üstü Get."
        - hold: "Tut", "Nötr", "Endekse Paralel", "End. Paralel Get."
        - sell: "Sat", "Endeks Altı Getiri", "Endeks Altı Get."
        - strongSell: "Güçlü Sat"

        Args:
            symbol: Stock symbol (e.g., "THYAO").

        Returns:
            Dictionary with counts for each recommendation category.
        """
        symbol = symbol.upper().replace(".IS", "").replace(".E", "")

        # Check cache
        cache_key = f"hedeffiyat_recsummary_{symbol}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        result = {
            "strongBuy": 0,
            "buy": 0,
            "hold": 0,
            "sell": 0,
            "strongSell": 0,
        }

        try:
            # Get stock page URL
            page_url = self._get_stock_url(symbol)
            if not page_url:
                return result

            # Fetch stock page
            headers = {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            }
            response = self._client.get(page_url, headers=headers, timeout=15)
            html = response.text
            if not html:
                return result

            # The summary next to the number of institutions. The cards further down also
            # include the superseded recommendations.
            start = html.find("Kurum Sayısı")
            block = html[start : html.find("senetKodTemelAnaliz", start)] if start >= 0 else ""
            pattern = r'<label[^>]*>([^<]+)</label>\s*<span[^>]*bg-(\w+)[^>]*>\s*(\d+)\s*</span>'
            for text, color, count in re.findall(pattern, block):
                category = self._RECOMMENDATIONS.get(
                    text.strip().replace("İ", "i").lower()
                ) or self._COLORS.get(color)
                if category:
                    result[category] += int(count)

            # Cache if we found any recommendations
            if sum(result.values()) > 0:
                self._cache_set(cache_key, result, self.CACHE_DURATION)

            return result

        except Exception as e:
            raise APIError(f"Failed to fetch analyst data for {symbol}: {e}") from e

    def _get_stock_url(self, symbol: str) -> str | None:
        """
        Get the hedeffiyat.com.tr URL for a stock symbol.

        Args:
            symbol: Stock symbol.

        Returns:
            Full URL or None if not found.
        """
        # Check URL cache
        if symbol in self._url_cache:
            return self._url_cache[symbol]

        try:
            # Fetch the stock list page to find URL mapping
            headers = {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
                "Upgrade-Insecure-Requests": "1",
            }

            response = self._client.get(
                f"{self.BASE_URL}/senetler",
                headers=headers,
                timeout=15,
            )
            # Note: Server may return 404 but still serve content
            # Only check if we got a response with content
            if not response.text:
                return None

            # Search for the stock link in option values
            # Pattern: value="/senet/thyao-turk-hava-yollari-a.o.-410"
            pattern = rf'value="(/senet/{symbol.lower()}-[^"]+)"'
            match = re.search(pattern, response.text, re.IGNORECASE)

            if match:
                url = f"{self.BASE_URL}{match.group(1)}"
                self._url_cache[symbol] = url
                return url

            return None

        except Exception as e:
            raise APIError(f"Failed to look up {symbol} on hedeffiyat.com.tr: {e}") from e

    def _search_stock_url(self, symbol: str) -> str | None:
        """
        Search for stock URL using the search functionality.

        Args:
            symbol: Stock symbol.

        Returns:
            Stock page URL or None.
        """
        try:
            # Use search page
            headers = {
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "tr-TR,tr;q=0.9",
            }

            response = self._client.get(
                self.SEARCH_URL,
                params={"q": symbol},
                headers=headers,
                timeout=15,
            )
            response.raise_for_status()

            # Look for stock link in search results
            pattern = rf'href="(/senet/{symbol.lower()}-[^"]+)"'
            match = re.search(pattern, response.text, re.IGNORECASE)

            if match:
                url = f"{self.BASE_URL}{match.group(1)}"
                self._url_cache[symbol] = url
                return url

            return None

        except Exception:
            return None

    def _parse_price_targets(self, html: str) -> dict[str, float | int | None]:
        """
        Parse price target data from HTML.

        Args:
            html: Page HTML content.

        Returns:
            Dictionary with price target data.
        """
        result = {
            "current": None,
            "low": None,
            "high": None,
            "mean": None,
            "median": None,
            "numberOfAnalysts": None,
        }

        try:
            # The site no longer publishes the current price: a "0,00 ₺" is left in an HTML
            # comment. Ticker.analyst_price_targets fills it in from the quote.

            # Highest target: "En Yüksek Tahmin" followed by badge with price
            high_match = re.search(
                r'En\s*Yüksek\s*Tahmin</div>\s*<div[^>]*>\s*([\d.,]+)\s*₺',
                html,
                re.IGNORECASE | re.DOTALL,
            )
            if high_match:
                result["high"] = self._parse_number(high_match.group(1))

            # Lowest target: "En Düşük Tahmin" followed by badge with price
            low_match = re.search(
                r'En\s*Düşük\s*Tahmin</div>\s*<div[^>]*>\s*([\d.,]+)\s*₺',
                html,
                re.IGNORECASE | re.DOTALL,
            )
            if low_match:
                result["low"] = self._parse_number(low_match.group(1))

            # Average price: "Ortalama Fiyat Tahmini" followed by badge
            avg_match = re.search(
                r'Ortalama\s*Fiyat\s*Tahmini</div>\s*<div[^>]*>\s*([\d.,]+)\s*₺',
                html,
                re.IGNORECASE | re.DOTALL,
            )
            if avg_match:
                result["mean"] = self._parse_number(avg_match.group(1))

            # Analyst count: "Kurum Sayısı" followed by <strong>19</strong>
            count_match = re.search(
                r'Kurum\s*Sayısı.*?<strong[^>]*>\s*(\d+)\s*</strong>',
                html,
                re.IGNORECASE | re.DOTALL,
            )
            if count_match:
                result["numberOfAnalysts"] = int(count_match.group(1))

            result["median"] = self._median_target(html, result)

            return result

        except Exception:
            return result

    def _median_target(
        self, html: str, summary: dict[str, float | int | None]
    ) -> float | None:
        """Median of the current targets, one per institution.

        The page lists the current targets first and the superseded ones after them, without
        telling them apart. The first N are the current ones if they add up to the summary.
        """
        count, mean = summary["numberOfAnalysts"], summary["mean"]
        if not count or mean is None:
            return None
        cards = re.findall(r"<p>\s*Hedef\s*Fiyat\s*</p>.*?([\d.,]+)\s*₺", html, re.DOTALL)
        targets = [value for card in cards[:count] if (value := self._parse_number(card))]
        if (
            len(targets) != count
            or min(targets) != summary["low"]
            or max(targets) != summary["high"]
            or abs(sum(targets) / count - mean) > 0.02
        ):
            return None
        return round(median(targets), 2)

    def _parse_number(self, text: str) -> float | None:
        """
        Parse a Turkish-formatted number.

        Args:
            text: Number string (e.g., "1.234,56" or "1234.56").

        Returns:
            Float value or None.
        """
        if not text:
            return None

        try:
            # Remove spaces
            text = text.strip()

            # Handle Turkish format: 1.234,56 -> 1234.56
            if "," in text and "." in text:
                # Turkish format: dots are thousands, comma is decimal
                text = text.replace(".", "").replace(",", ".")
            elif "," in text:
                # Comma might be decimal separator
                text = text.replace(",", ".")

            return float(text)
        except (ValueError, TypeError):
            return None


# Singleton
_provider: HedeFiyatProvider | None = None


def get_hedeffiyat_provider() -> HedeFiyatProvider:
    """Get singleton provider instance."""
    global _provider
    if _provider is None:
        _provider = HedeFiyatProvider()
    return _provider
