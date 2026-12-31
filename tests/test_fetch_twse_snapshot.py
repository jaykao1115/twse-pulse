"""Unit tests for TPEx best-effort fetching and metadata in scripts/fetch_twse_snapshot.py."""

from __future__ import annotations

import json
import sys
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_twse_snapshot as fts  # noqa: E402
import notify_telegram as nt  # noqa: E402


def test_fetch_tpex_safe_returns_list_on_success() -> None:
    sample_rows = [
        {"SecuritiesCompanyCode": "8299", "CompanyName": "群聯", "Close": "1420.00"},
        {"SecuritiesCompanyCode": "00679B", "CompanyName": "元大美債20年", "Close": "26.91"},
    ]
    with mock.patch.object(fts, "_http_get_json", return_value=sample_rows) as mocked:
        result = fts.fetch_tpex_safe("TPEX_QUOTES")

    assert result == sample_rows
    mocked.assert_called_once_with(fts.TPEX_OPENAPI_URLS["TPEX_QUOTES"], timeout=30)


def test_fetch_tpex_safe_retries_on_http_522_and_succeeds_on_second_attempt() -> None:
    sample_rows = [{"SecuritiesCompanyCode": "1815", "CompanyName": "富喬", "Close": "106.50"}]
    http_522 = urllib.error.HTTPError(
        url=fts.TPEX_OPENAPI_URLS["TPEX_QUOTES"],
        code=522,
        msg="Origin Connection Time-out",
        hdrs=None,
        fp=None,
    )
    with (
        mock.patch.object(fts, "_http_get_json", side_effect=[http_522, sample_rows]) as mocked_get,
        mock.patch.object(fts.time, "sleep") as mocked_sleep,
    ):
        result = fts.fetch_tpex_safe("TPEX_QUOTES", retries=3, backoff_base=2.0)

    assert result == sample_rows
    assert mocked_get.call_count == 2
    mocked_sleep.assert_called_once_with(2.0)


def test_fetch_tpex_safe_returns_empty_list_on_network_error_after_retries() -> None:
    with (
        mock.patch.object(
            fts,
            "_http_get_json",
            side_effect=urllib.error.URLError("connection timed out"),
        ) as mocked_get,
        mock.patch.object(fts.time, "sleep") as mocked_sleep,
    ):
        result = fts.fetch_tpex_safe("TPEX_QUOTES", retries=3, backoff_base=2.0)

    assert result == []
    assert mocked_get.call_count == 3
    assert [c.args[0] for c in mocked_sleep.call_args_list] == [2.0, 4.0]


def test_fetch_tpex_safe_returns_empty_list_on_http_error_or_non_list() -> None:
    with (
        mock.patch.object(
            fts,
            "_http_get_json",
            side_effect=urllib.error.HTTPError(
                url=fts.TPEX_OPENAPI_URLS["TPEX_PERATIO"],
                code=503,
                msg="Service Unavailable",
                hdrs=None,
                fp=None,
            ),
        ),
        mock.patch.object(fts.time, "sleep"),
    ):
        assert fts.fetch_tpex_safe("TPEX_PERATIO") == []

    with mock.patch.object(fts, "_http_get_json", return_value={"error": "unexpected"}):
        assert fts.fetch_tpex_safe("TPEX_PERATIO") == []

    assert fts.fetch_tpex_safe("UNKNOWN_KEY") == []


def test_preserve_tpex_from_previous_carries_forward_empty_tpex_only() -> None:
    prev_snapshot = {
        "raw": {
            "TPEX_QUOTES": [{"SecuritiesCompanyCode": "1815", "CompanyName": "富喬", "Close": "106.50"}],
            "TPEX_PERATIO": [{"SecuritiesCompanyCode": "1815", "PriceEarningRatio": "25.98"}],
        }
    }
    raw = {
        "STOCK_DAY_ALL": [{"Code": "2330", "Name": "台積電"}],
        "TPEX_QUOTES": [],
        "TPEX_PERATIO": [{"SecuritiesCompanyCode": "8299", "PriceEarningRatio": "20.10"}],
    }

    preserved = fts.preserve_tpex_from_previous(raw, prev_snapshot)

    assert preserved == ["TPEX_QUOTES"]
    assert raw["TPEX_QUOTES"] == prev_snapshot["raw"]["TPEX_QUOTES"]
    assert raw["TPEX_PERATIO"] == [{"SecuritiesCompanyCode": "8299", "PriceEarningRatio": "20.10"}]


def test_main_preserves_previous_tpex_snapshot_on_transient_empty_fetch(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    history_dir = data_dir / "history"
    data_dir.mkdir(parents=True)
    prev_payload = {
        "meta": {"endpoint_counts": {"TPEX_QUOTES": 1, "TPEX_PERATIO": 1}},
        "raw": {
            "TPEX_QUOTES": [{"SecuritiesCompanyCode": "1815", "CompanyName": "富喬", "Close": "106.50"}],
            "TPEX_PERATIO": [{"SecuritiesCompanyCode": "1815", "PriceEarningRatio": "25.98"}],
        },
    }
    (data_dir / "latest.json").write_text(json.dumps(prev_payload, ensure_ascii=False), encoding="utf-8")

    with (
        mock.patch.object(fts, "DATA_DIR", data_dir),
        mock.patch.object(fts, "HISTORY_DIR", history_dir),
        mock.patch.object(fts, "fetch_fmtqik_rwd", return_value=([{"Date": "115/12/17", "TAIEX": "23,000", "Change": "+50", "TradeValue": "350000000000"}], "20261217")),
        mock.patch.object(fts, "fetch_openapi_safe", return_value=[{"Code": "2330"}]),
        mock.patch.object(fts, "fetch_mi_index_rwd", return_value=([{"Code": "2330", "Name": "台積電"}], [{"指數": "半導體"}], "20261217")),
        mock.patch.object(fts, "fetch_bwibbu_rwd", return_value=[{"Code": "2330"}]),
        mock.patch.object(fts, "fetch_t86_smart", return_value={"stat": "OK", "date": "20261217", "fields": ["證券代號", "證券名稱"], "data": [["2330", "台積電"]]}),
        mock.patch.object(fts, "fetch_tpex_safe", return_value=[]),
        mock.patch.object(sys, "argv", ["fetch_twse_snapshot.py", "--session", "postmarket"]),
    ):
        rc = fts.main()

    assert rc == 0
    latest = json.loads((data_dir / "latest.json").read_text(encoding="utf-8"))
    meta = json.loads((data_dir / "meta.json").read_text(encoding="utf-8"))
    assert latest["raw"]["TPEX_QUOTES"] == prev_payload["raw"]["TPEX_QUOTES"]
    assert latest["raw"]["TPEX_PERATIO"] == prev_payload["raw"]["TPEX_PERATIO"]
    assert meta["endpoint_counts"]["TPEX_QUOTES"] == 1
    assert meta["endpoint_counts"]["TPEX_PERATIO"] == 1
    assert meta["preserved_endpoints"] == ["TPEX_QUOTES", "TPEX_PERATIO"]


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
    assert "preserved_endpoints" not in meta
    counts = meta["endpoint_counts"]
    assert counts["STOCK_DAY_ALL"] == 1
    assert counts["BWIBBU_ALL"] == 1
    assert counts["STOCK_DAY_AVG_ALL"] == 1
    assert counts["FMTQIK"] == 1
    assert counts["MI_INDEX"] == 1
    assert counts["T86"] == 1
    assert counts["TPEX_QUOTES"] == 2
    assert counts["TPEX_PERATIO"] == 1


def test_notify_telegram_counts_six_core_twse_endpoints_and_reports_tpex_separately() -> None:
    meta = {
        "session_label": "盤後 18:00",
        "updated_at_taipei": "2026-12-17 18:26 Asia/Taipei",
        "trade_date": "115/12/17",
        "t86_date": "20261217",
        "taiex": "23,000.00",
        "taiex_change": "+100.00",
        "trade_value_billion_twd": 3500.0,
        "stock_count": 1401,
        "endpoint_counts": {
            "STOCK_DAY_ALL": 1401,
            "BWIBBU_ALL": 1087,
            "STOCK_DAY_AVG_ALL": 30233,
            "FMTQIK": 13,
            "MI_INDEX": 270,
            "T86": 1338,
            "TPEX_QUOTES": 1022,
            "TPEX_PERATIO": 896,
        },
        "top_both_buy_5": [],
    }
    msg = nt.build_message(meta, "https://jaykao1115.github.io/twse-pulse/")
    assert "6/6 正常" in msg
    assert "8/6" not in msg
    assert "上櫃 TPEx：1,022 筆" in msg

    meta_preserved = {**meta, "preserved_endpoints": ["TPEX_QUOTES", "TPEX_PERATIO"]}
    msg_preserved = nt.build_message(meta_preserved, "")
    assert "上櫃 TPEx：1,022 筆（沿用前次快照）" in msg_preserved

    meta_no_tpex = {
        **meta,
        "endpoint_counts": {**meta["endpoint_counts"], "TPEX_QUOTES": 0, "TPEX_PERATIO": 0},
    }
    msg_no_tpex = nt.build_message(meta_no_tpex, "")
    assert "6/6 正常" in msg_no_tpex
    assert "上櫃 TPEx：0 筆（尚未同步）" in msg_no_tpex


def test_parse_roc_date_to_iso_supports_roc_iso_and_compact_formats() -> None:
    assert fts.parse_roc_date_to_iso("115/12/30") == "2026-12-30"
    assert fts.parse_roc_date_to_iso("115/1/2") == "2026-01-02"
    assert fts.parse_roc_date_to_iso("2026-12-30") == "2026-12-30"
    assert fts.parse_roc_date_to_iso("20261230") == "2026-12-30"
    assert fts.parse_roc_date_to_iso("--") is None
    assert fts.parse_roc_date_to_iso("115/02/30") is None


def test_resolve_history_archive_date_uses_trade_date_for_midnight_delayed_postmarket() -> None:
    from datetime import datetime

    # Delayed Dec 30 postmarket running at Dec 31 04:32 TST -> must stamp 2026-12-30
    delayed_tp = datetime(2026, 12, 31, 4, 32, tzinfo=fts.TAIPEI_TZ)
    assert (
        fts.resolve_history_archive_date(
            "postmarket", delayed_tp, {"trade_date": "115/12/30", "t86_date": "20261230"}
        )
        == "2026-12-30"
    )
    # Fallback to t86_date if trade_date is missing
    assert (
        fts.resolve_history_archive_date(
            "postmarket", delayed_tp, {"trade_date": "--", "t86_date": "20261230"}
        )
        == "2026-12-30"
    )
    # Fallback to yesterday if both missing
    assert (
        fts.resolve_history_archive_date(
            "postmarket", delayed_tp, {"trade_date": "--", "t86_date": "--"}
        )
        == "2026-12-30"
    )
    # Normal postmarket at 17:48 TST uses today
    normal_pm = datetime(2026, 12, 31, 17, 48, tzinfo=fts.TAIPEI_TZ)
    assert (
        fts.resolve_history_archive_date(
            "postmarket", normal_pm, {"trade_date": "115/12/30", "t86_date": "20261230"}
        )
        == "2026-12-31"
    )
    # Premarket at 07:48 TST always uses today even though trade_date is yesterday
    normal_am = datetime(2026, 12, 31, 7, 48, tzinfo=fts.TAIPEI_TZ)
    assert (
        fts.resolve_history_archive_date(
            "premarket", normal_am, {"trade_date": "115/12/30", "t86_date": "20261230"}
        )
        == "2026-12-31"
    )

