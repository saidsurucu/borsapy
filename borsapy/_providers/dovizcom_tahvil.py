"""Doviz.com Bond/Tahvil provider for borsapy."""

import re
from typing import Any

from bs4 import BeautifulSoup

from borsapy._providers.base import BaseProvider
from borsapy.cache import TTL
from borsapy.exceptions import APIError, DataNotAvailableError


class DovizcomTahvilProvider(BaseProvider):
    """
    Provider for Turkish government bond yields from doviz.com.

    URL: https://www.doviz.com/tahvil
    """

    BASE_URL = "https://www.doviz.com/tahvil"

    # The page lists other countries' bonds too: /tahvil/abd-10-yillik-tahvil.
    TURKISH_BOND_URL = re.compile(r"/tahvil/tr-(\d+)-yillik-tahvil")

    def _parse_float(self, text: str) -> float | None:
        """Parse float from Turkish-formatted text."""
        try:
            cleaned = text.strip().replace(",", ".").replace("%", "")
            return float(cleaned)
        except (ValueError, AttributeError):
            return None

    def get_bond_yields(self) -> list[dict[str, Any]]:
        """
        Get current Turkish government bond yields.

        Returns:
            List of bond data with name, maturity, yield, change, etc.

        Raises:
            APIError: If API request fails.
            DataNotAvailableError: If bond data not found.
        """
        cache_key = "dovizcom:tahvil:all"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        try:
            response = self._get(self.BASE_URL)
            soup = BeautifulSoup(response.content, "html.parser")

            table = soup.find("table", id="bonds")
            if not table:
                raise DataNotAvailableError("Bond table not found on page")

            bonds = []

            for row in table.find_all("tr"):
                link = row.find("a", href=self.TURKISH_BOND_URL)
                cells = row.find_all("td")
                if link is None or len(cells) < 3:
                    continue

                yield_rate = self._parse_float(cells[1].text)
                if yield_rate is None:
                    continue
                change_pct = self._parse_float(cells[2].text)
                years = self.TURKISH_BOND_URL.search(link["href"]).group(1)

                bonds.append(
                    {
                        "name": link.get_text(strip=True),
                        "maturity": f"{years}Y",
                        "yield": yield_rate,
                        "yield_decimal": yield_rate / 100,
                        "change": (
                            yield_rate * (change_pct / 100) if change_pct is not None else None
                        ),
                        "change_pct": change_pct,
                        "url": link["href"],
                    }
                )

            if not bonds:
                raise DataNotAvailableError("No bond data found")

            self._cache_set(cache_key, bonds, TTL.FX_RATES)
            return bonds

        except (DataNotAvailableError, APIError):
            raise
        except Exception as e:
            raise APIError(f"Failed to fetch bond yields: {e}") from e

    def get_bond(self, maturity: str) -> dict[str, Any]:
        """
        Get a specific bond by maturity.

        Args:
            maturity: Bond maturity (2Y, 5Y, 10Y).

        Returns:
            Bond data dict.

        Raises:
            DataNotAvailableError: If bond not found.
        """
        maturity = maturity.upper()
        bonds = self.get_bond_yields()

        for bond in bonds:
            if bond["maturity"] == maturity:
                return bond

        raise DataNotAvailableError(f"Bond with maturity {maturity} not found")

    def get_10y_yield(self) -> float | None:
        """
        Get current 10-year Turkish government bond yield as decimal.

        Useful for DCF calculations.

        Returns:
            10Y bond yield as decimal (e.g., 0.28 for 28%).
        """
        try:
            bond = self.get_bond("10Y")
            return bond.get("yield_decimal")
        except DataNotAvailableError:
            return None


# Singleton instance
_provider: DovizcomTahvilProvider | None = None


def get_tahvil_provider() -> DovizcomTahvilProvider:
    """Get the singleton tahvil provider instance."""
    global _provider
    if _provider is None:
        _provider = DovizcomTahvilProvider()
    return _provider
