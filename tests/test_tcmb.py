"""Tests for TCMB interest rates."""

from datetime import datetime
from unittest.mock import MagicMock

import pandas as pd
import pytest

from borsapy._providers.tcmb_rates import TCMBRatesProvider
from borsapy.exceptions import DataNotAvailableError
from borsapy.tcmb import TCMB, policy_rate

# =============================================================================
# TCMB Class Tests
# =============================================================================


class TestTCMB:
    """Tests for TCMB class."""

    @pytest.fixture
    def tcmb(self):
        """TCMB instance for testing."""
        return TCMB()

    def test_policy_rate_type(self, tcmb):
        """Test policy_rate returns float or None."""
        rate = tcmb.policy_rate
        assert rate is None or isinstance(rate, float)

    def test_policy_rate_range(self, tcmb):
        """Test policy_rate is in reasonable range if available."""
        rate = tcmb.policy_rate
        if rate is not None:
            assert 0 < rate < 100, f"Policy rate {rate}% seems unreasonable"

    def test_overnight_structure(self, tcmb):
        """Test overnight returns dict with borrowing and lending."""
        overnight = tcmb.overnight
        assert isinstance(overnight, dict)
        assert "borrowing" in overnight
        assert "lending" in overnight

    def test_overnight_values(self, tcmb):
        """Test overnight values are float or None."""
        overnight = tcmb.overnight
        assert overnight["borrowing"] is None or isinstance(overnight["borrowing"], float)
        assert overnight["lending"] is None or isinstance(overnight["lending"], float)

    def test_late_liquidity_structure(self, tcmb):
        """Test late_liquidity returns dict with borrowing and lending."""
        late_liquidity = tcmb.late_liquidity
        assert isinstance(late_liquidity, dict)
        assert "borrowing" in late_liquidity
        assert "lending" in late_liquidity

    def test_late_liquidity_values(self, tcmb):
        """Test late_liquidity values are float or None."""
        late_liquidity = tcmb.late_liquidity
        assert late_liquidity["borrowing"] is None or isinstance(late_liquidity["borrowing"], float)
        assert late_liquidity["lending"] is None or isinstance(late_liquidity["lending"], float)

    def test_rates_dataframe(self, tcmb):
        """Test rates returns DataFrame with expected columns."""
        rates = tcmb.rates
        assert isinstance(rates, pd.DataFrame)
        assert "type" in rates.columns
        assert "borrowing" in rates.columns
        assert "lending" in rates.columns

    def test_rates_row_count(self, tcmb):
        """Test rates has 3 rows (policy, overnight, late_liquidity)."""
        rates = tcmb.rates
        assert len(rates) == 3

    def test_history_returns_dataframe(self, tcmb):
        """Test history returns DataFrame."""
        hist = tcmb.history("policy")
        assert isinstance(hist, pd.DataFrame)

    def test_history_columns(self, tcmb):
        """Test history DataFrame has expected columns."""
        hist = tcmb.history("policy")
        if not hist.empty:
            assert "borrowing" in hist.columns or "lending" in hist.columns

    def test_history_period_filter(self, tcmb):
        """Test history with period filter."""
        hist_all = tcmb.history("policy")
        hist_1y = tcmb.history("policy", period="1y")
        # 1y should have equal or fewer rows than all
        assert len(hist_1y) <= len(hist_all)

    def test_history_invalid_rate_type(self, tcmb):
        """Test history raises error for invalid rate_type."""
        with pytest.raises(ValueError):
            tcmb.history("invalid_type")

    def test_repr(self, tcmb):
        """Test string representation."""
        repr_str = repr(tcmb)
        assert "TCMB" in repr_str


# =============================================================================
# Shortcut Function Tests
# =============================================================================


class TestPolicyRateFunction:
    """Tests for policy_rate() shortcut function."""

    def test_returns_float_or_none(self):
        """Test policy_rate() returns float or None."""
        rate = policy_rate()
        assert rate is None or isinstance(rate, float)

    def test_matches_class_property(self):
        """Test shortcut function matches class property."""
        func_rate = policy_rate()
        class_rate = TCMB().policy_rate
        assert func_rate == class_rate


class TestRateTable:
    """The page has listed the rates oldest first since late 2026."""

    HTML = (
        "<table><tr><th>Tarih</th></tr>"
        "<tr><td>20.05.2010</td><td>-</td><td>7,00</td></tr>"
        "<tr><td>23.01.26</td><td>-</td><td>37,00</td></tr>"
        "<tr><td>23.10.2026</td><td>-</td><td>36,00</td></tr></table>"
    )

    def _provider(self, html):
        provider = TCMBRatesProvider()
        provider._cache_get = lambda key: None
        provider._cache_set = lambda *args: None
        provider._get = lambda url: MagicMock(text=html)
        return provider

    def test_latest_rate_by_date(self):
        assert self._provider(self.HTML).get_policy_rate() == {
            "date": datetime(2026, 10, 23), "lending": 36.0,
        }  # fmt: skip

    def test_missing_table_raises(self):
        with pytest.raises(DataNotAvailableError):
            self._provider("<html></html>").get_policy_rate()
