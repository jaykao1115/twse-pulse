"""Unit tests for TPEx best-effort fetching and metadata in scripts/fetch_twse_snapshot.py."""

from __future__ import annotations

import sys
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_twse_snapshot as fts  # noqa: E402


def test_fetch_tpex_safe_returns_list_on_success() -> None:
    sample_rows = [
        {"SecuritiesCompanyCode": "8299", "CompanyName": "群聯", "Close": "1420.00"},
        {"SecuritiesCompanyCode": "00679B", "CompanyName": "元大美債20年", "Close": "26.91"},
    ]
    with mock.patch.object(fts, "_http_get_json", return_value=sample_rows) as mocked:
        result = fts.fetch_tpex_safe("TPEX_QUOTES")

    assert result == sample_rows
    mocked.assert_called_once_with(fts.TPEX_OPENAPI_URLS["TPEX_QUOTES"], timeout=20)


def test_fetch_tpex_safe_returns_empty_list_on_network_error() -> None:
    with mock.patch.object(
        fts,
        "_http_get_json",
        side_effect=urllib.error.URLError("connection timed out"),
    ):
        result = fts.fetch_tpex_safe("TPEX_QUOTES")

    assert result == []


def test_fetch_tpex_safe_returns_empty_list_on_http_error_or_non_list() -> None:
    with mock.patch.object(
        fts,
        "_http_get_json",
        side_effect=urllib.error.HTTPError(
            url=fts.TPEX_OPENAPI_URLS["TPEX_PERATIO"],
            code=503,
            msg="Service Unavailable",
            hdrs=None,
            fp=None,
        ),
    ):
        assert fts.fetch_tpex_safe("TPEX_PERATIO") == []

    with mock.patch.object(fts, "_http_get_json", return_value={"error": "unexpected"}):
        assert fts.fetch_tpex_safe("TPEX_PERATIO") == []

    assert fts.fetch_tpex_safe("UNKNOWN_KEY") == []


def test_compute_pulse_meta_preserves_twse_counts_and_adds_tpex_counts() -> None:
    raw = {
        "STOCK_DAY_ALL": [{"Code": "2330", "Name": "台積電"}],
        "BWIBBU_ALL": [{"Code": "2330"}],
        "STOCK_DAY_AVG_ALL": [{"Code": "2330"}],
        "FMTQIK": [{"Date": "115/12/15", "TAIEX": "23,000.00", "Change": "100.00", "TradeValue": "350000000000"}],
        "MI_INDEX": [{"指數": "半導體類指數"}],
        "T86": {"stat": "OK", "date": "20261215", "fields": ["證券代號", "證券名稱"], "data": [["2330", "台積電"]]},
        "TPEX_QUOTES": [
            {"SecuritiesCompanyCode": "8299", "CompanyName": "群聯"},
            {"SecuritiesCompanyCode": "6488", "CompanyName": "環球晶"},
        ],
        "TPEX_PERATIO": [{"SecuritiesCompanyCode": "8299", "PriceEarningRatio": "20.5"}],
    }

    meta = fts.compute_pulse_meta(raw, "postmarket", "2026-12-15 18:00 Asia/Taipei")

    assert meta["stock_count"] == 1
    counts = meta["endpoint_counts"]
    assert counts["STOCK_DAY_ALL"] == 1
    assert counts["BWIBBU_ALL"] == 1
    assert counts["STOCK_DAY_AVG_ALL"] == 1
    assert counts["FMTQIK"] == 1
    assert counts["MI_INDEX"] == 1
    assert counts["T86"] == 1
    assert counts["TPEX_QUOTES"] == 2
    assert counts["TPEX_PERATIO"] == 1
