"""Stock screener: names that match nothing must raise, not widen the result."""

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from borsapy._providers.isyatirim_screener import IsyatirimScreenerProvider
from borsapy.exceptions import APIError, DataNotAvailableError
from borsapy.screener import Screener

PAGE = """<select id="ctl00_ctl99_g_1234_ctl00_ddlStockSector">
<option value="">Sektör Seçiniz</option><option value="0001">Bankacılık</option>
<option value="0040">İletişim</option></select>"""


@pytest.fixture
def provider():
    instance = IsyatirimScreenerProvider.__new__(IsyatirimScreenerProvider)
    instance._init_session = lambda: None
    instance._get = MagicMock(return_value=MagicMock(content=PAGE))
    return instance


def test_sector_list_survives_a_new_id_prefix(provider):
    assert provider._extract_sectors_from_page() == [
        {"id": "0001", "name": "Bankacılık"}, {"id": "0040", "name": "İletişim"},
    ]  # fmt: skip


def test_missing_sector_list_raises(provider):
    provider._get.return_value.content = "<html></html>"
    with pytest.raises(APIError, match="sector list"):
        provider._extract_sectors_from_page()


@pytest.fixture
def screener():
    instance = Screener()
    instance._provider = MagicMock()
    instance._provider.get_sectors.return_value = [
        {"id": "0001", "name": "Bankacılık"}, {"id": "0040", "name": "İletişim"},
    ]  # fmt: skip
    return instance


@pytest.mark.parametrize(
    "name, code",
    [("Bankacılık", "0001"), ("bankacılık", "0001"), ("BANKACILIK", "0001"),
     ("iletişim", "0040"), ("0040", "0040")],
)  # fmt: skip
def test_sector_names(screener, name, code):
    assert screener.set_sector(name)._sector == code


def test_unknown_sector_raises(screener):
    with pytest.raises(ValueError, match="Enerji"):
        screener.set_sector("Enerji")


def test_index_without_components_raises(screener):
    df = pd.DataFrame({"symbol": ["AKBNK"]})
    with patch("borsapy._providers.bist_index.get_bist_index_provider") as index:
        index.return_value.get_components.return_value = []
        with pytest.raises(DataNotAvailableError):
            screener._filter_by_index(df, "XYZ")
