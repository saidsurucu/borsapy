"""Doviz.com Economic Calendar provider for borsapy."""

import re
from datetime import datetime, timedelta
from typing import Any

import pandas as pd
from bs4 import BeautifulSoup

from borsapy._providers.base import BaseProvider
from borsapy.cache import TTL
from borsapy.exceptions import APIError, DataNotAvailableError


class DovizcomCalendarProvider(BaseProvider):
    """
    Provider for economic calendar data from doviz.com.

    API: https://www.doviz.com/calendar/getCalendarEvents
    """

    BASE_URL = "https://www.doviz.com/calendar/getCalendarEvents"
    BEARER_TOKEN = "d00c1214cbca6a7a1b4728a8cc78cd69ba99e0d2ddb6d0687d2ed34f6a547b48"

    IMPORTANCE_LEVELS = ("low", "mid", "high")

    # Country code mapping
    COUNTRY_MAP = {
        "TR": "Türkiye",
        "US": "ABD",
        "EU": "Euro Bölgesi",
        "DE": "Almanya",
        "GB": "İngiltere",
        "JP": "Japonya",
        "CN": "Çin",
        "FR": "Fransa",
        "IT": "İtalya",
        "CA": "Kanada",
        "AU": "Avustralya",
        "CH": "İsviçre",
        "KR": "Güney Kore",
        "BR": "Brezilya",
        "IN": "Hindistan",
        "RU": "Rusya",
    }

    # Turkish month names
    TURKISH_MONTHS = {
        "Ocak": 1,
        "Şubat": 2,
        "Mart": 3,
        "Nisan": 4,
        "Mayıs": 5,
        "Haziran": 6,
        "Temmuz": 7,
        "Ağustos": 8,
        "Eylül": 9,
        "Ekim": 10,
        "Kasım": 11,
        "Aralık": 12,
    }

    def _get_auth_headers(self) -> dict[str, str]:
        """Get headers with Bearer token for doviz.com API."""
        return {
            **self.DEFAULT_HEADERS,
            "Authorization": f"Bearer {self.BEARER_TOKEN}",
            "Accept": "application/json",
        }

    def _parse_turkish_date(self, date_str: str) -> datetime | None:
        """Parse Turkish date format like '30 Haziran 2025'."""
        try:
            parts = date_str.strip().split()
            if len(parts) == 3:
                day = int(parts[0])
                month = self.TURKISH_MONTHS.get(parts[1])
                year = int(parts[2])
                if month:
                    return datetime(year, month, day)
        except (ValueError, IndexError):
            pass
        return None

    def _parse_time(self, time_str: str) -> str | None:
        """Parse time string like '10:00'."""
        if not time_str:
            return None
        time_str = time_str.strip()
        if re.match(r"^\d{1,2}:\d{2}$", time_str):
            return time_str
        return None

    def _extract_period(self, event_name: str) -> str:
        """Extract period from event name like 'Enflasyon (Haziran)'."""
        match = re.search(r"\(([^)]+)\)$", event_name)
        if match:
            return match.group(1)
        return ""

    def _parse_html(
        self, html_content: str, country_code: str
    ) -> list[dict[str, Any]]:
        """Parse HTML content and extract economic events."""
        soup = BeautifulSoup(html_content, "html.parser")
        events: dict[tuple, dict[str, Any]] = {}

        # Four panes: today, tomorrow, this week, this month. They overlap, so an event
        # is kept once.
        for pane in soup.find_all("div", id=re.compile(r"^calendar-content-\d+$")):
            # A pane is a flat run of heading, table, heading, table...: the date of a
            # row is the heading that most recently preceded it.
            current_date = None
            for block in pane.find_all("div", recursive=False):
                if "text-bold" in (block.get("class") or []):
                    current_date = self._parse_turkish_date(block.get_text(strip=True))
                    continue
                if current_date is None:
                    continue
                for row in block.find_all("tr"):
                    event = self._parse_row(row, current_date, country_code)
                    if event:
                        events[(event["date"], event["time"], event["event"])] = event

        return list(events.values())

    def _parse_row(
        self, row: Any, event_date: datetime, country_code: str
    ) -> dict[str, Any] | None:
        """Read one table row; header rows have no <td> and give None."""
        cells = [" ".join(td.get_text(" ", strip=True).split()) for td in row.find_all("td")]
        if len(cells) < 7 or not cells[3]:
            return None
        marker = row.find("span", class_="importance")
        importance = next(
            (c for c in (marker.get("class") if marker else []) if c in self.IMPORTANCE_LEVELS),
            "low",
        )
        return {
            "date": event_date,
            "time": self._parse_time(cells[0]),
            "country_code": country_code,
            "country": self.COUNTRY_MAP.get(country_code, country_code),
            "event": cells[3],
            "importance": importance,
            "period": self._extract_period(cells[3]),
            "actual": cells[4] or None,
            "forecast": cells[5] or None,
            "previous": cells[6] or None,
        }

    def get_economic_calendar(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
        countries: list[str] | None = None,
        importance: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Get economic calendar events.

        Args:
            start: Start date. Defaults to today.
            end: End date. Defaults to 7 days including start.
            countries: List of country codes (TR, US, EU, etc.). Defaults to ['TR', 'US'].
            importance: Filter by importance level ('low', 'mid', 'high').

        Returns:
            List of economic events with date, time, country, event, importance, etc.

        Raises:
            DataNotAvailableError: The window lies outside the published month.
        """
        # Defaults
        if start is None:
            start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        if end is None:
            end = start + timedelta(days=6)
        if countries is None:
            countries = ["TR", "US"]
        unknown = [c for c in countries if c not in self.COUNTRY_MAP]
        if unknown:
            raise ValueError(
                f"Unsupported country: {', '.join(unknown)}. "
                f"Supported: {', '.join(self.COUNTRY_MAP)}"
            )
        if importance is not None:
            importance = {"medium": "mid"}.get(importance.lower(), importance.lower())
            if importance not in self.IMPORTANCE_LEVELS:
                raise ValueError("importance must be 'low', 'mid' (or 'medium') or 'high'")

        published = [event for code in countries for event in self._published_events(code)]
        self._check_coverage(start, end, published)

        all_events = [
            event.copy()
            for event in published
            if start.date() <= event["date"].date() <= end.date()
            and (importance is None or event["importance"] == importance)
        ]

        # Sort by date and time
        all_events.sort(
            key=lambda x: (
                x["date"],
                x["time"] or "99:99",
            )
        )

        return all_events

    def _published_events(self, country_code: str) -> list[dict[str, Any]]:
        """Everything doviz.com currently lists for a country (the current month)."""
        cache_key = f"dovizcom:calendar:{country_code}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached
        try:
            data = self._get(
                self.BASE_URL,
                params={"country": country_code, "importance": "3,2,1"},
                headers=self._get_auth_headers(),
            ).json()
            html = data["calendarHTML"]
        except Exception as e:
            raise APIError(f"Failed to fetch calendar for {country_code}: {e}") from e
        events = self._parse_html(html, country_code)
        if not events and "<td" in html:
            raise APIError(
                f"Could not read the calendar for {country_code}; "
                "doviz.com's layout may have changed"
            )
        self._cache_set(cache_key, events, TTL.OHLCV_HISTORY)
        return events

    @staticmethod
    def _check_coverage(
        start: datetime, end: datetime, published: list[dict[str, Any]]
    ) -> None:
        """Raise when no part of the window is published; that is not "no events"."""
        dates = [event["date"].date() for event in published] + [datetime.now().date()]
        first = min(dates).replace(day=1)
        last_month_end = pd.Timestamp(datetime.now()).normalize() + pd.offsets.MonthEnd(0)
        last = max(max(dates), last_month_end.date())
        if start.date() > last or end.date() < first:
            raise DataNotAvailableError(
                f"doviz.com publishes the calendar for {first} to {last} only; "
                f"{start.date()} to {end.date()} is not available"
            )


# Singleton instance
_provider: DovizcomCalendarProvider | None = None


def get_calendar_provider() -> DovizcomCalendarProvider:
    """Get the singleton calendar provider instance."""
    global _provider
    if _provider is None:
        _provider = DovizcomCalendarProvider()
    return _provider
