"""Unit tests for scripts/build_paper_ledger.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_paper_ledger as bpl  # noqa: E402


def test_build_paper_ledger_with_audit_metrics_and_candidates(tmp_path: Path) -> None:
    pre_dir = tmp_path / "pre"
    post_dir = tmp_path / "post"
    (pre_dir / "2026-12-01").mkdir(parents=True)
    (post_dir / "2026-12-01").mkdir(parents=True)

    (pre_dir / "2026-12-01" / "watchlist_2026-12-01.json").write_text(
        json.dumps({"date": "2026-12-01", "swing": ["2344", "2313"], "daytrade": ["2615"]}),
        encoding="utf-8",
    )
    (post_dir / "2026-12-01" / "twse_close_facts_2026-12-01.json").write_text(
        json.dumps(
            {
                "target_date": "2026-12-01",
                "twse_fmtqik": {"latest": {"date": "2026-12-01", "taiex_close": 41500.0, "taiex_change": 200.0}},
                "twse_mi_index": {
                    "watchlist_official_ohlc": {
                        "2344": {"code": "2344", "name": "華邦電", "open": 100.0, "high": 105.0, "low": 99.0, "close": 104.0},
                        "2313": {"code": "2313", "name": "華通", "open": 200.0, "high": 202.0, "low": 195.0, "close": 196.0},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    (post_dir / "2026-12-01" / "audit_metrics_2026-12-01.json").write_text(
        json.dumps(
            {
                "swing": {
                    "items": [
                        {
                            "code": "2344",
                            "name": "華邦電",
                            "open": 100.0,
                            "high": 105.0,
                            "low": 99.0,
                            "close": 104.0,
                            "open_to_close_ret": 0.04,
                            "net_ret_est": 0.0362,
                            "verdict": "收盤站穩",
                        },
                        {
                            "code": "2313",
                            "name": "華通",
                            "open": 200.0,
                            "high": 202.0,
                            "low": 195.0,
                            "close": 196.0,
                            "open_to_close_ret": -0.02,
                            "net_ret_est": -0.0238,
                            "verdict": "失效",
                        },
                    ]
                },
                "daytrade": {
                    "items": [
                        {
                            "code": "2615",
                            "name": "萬海",
                            "open": 100.0,
                            "high": 102.0,
                            "low": 98.0,
                            "close": 101.0,
                            "open_to_close_ret": 0.01,
                            "net_ret_est": 0.0077,
                            "verdict": "盤中突破",
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (post_dir / "2026-12-01" / "postmarket_candidates_2026-12-01.json").write_text(
        json.dumps(
            {
                "regime": {"mode": "risk_on"},
                "swing_candidates": [{"code": "2344", "name": "華邦電", "close": 104.0, "score": 1.25}],
                "daytrade_candidates": [{"code": "2615", "name": "萬海", "close": 101.0, "score": 0.92}],
            }
        ),
        encoding="utf-8",
    )

    snap_path = tmp_path / "latest.json"
    snap_path.write_text(
        json.dumps(
            {
                "meta": {"t86_date": "20261201"},
                "raw": {
                    "STOCK_DAY_ALL": [
                        {"Code": "2344", "Name": "華邦電", "ClosingPrice": "106.00"},
                        {"Code": "2313", "Name": "華通", "ClosingPrice": "196.00"},
                        {"Code": "2615", "Name": "萬海", "ClosingPrice": "101.00"},
                    ]
                },
            }
        ),
        encoding="utf-8",
    )

    ledger = bpl.build_paper_ledger(
        premarket_dir=pre_dir,
        postmarket_dir=post_dir,
        snapshot_path=snap_path,
    )

    assert ledger["summary"]["tracked_days"] == 1
    assert ledger["summary"]["active_positions_count"] == 2
    assert ledger["summary"]["audited_swing_count"] == 2
    assert ledger["summary"]["swing_win_rate_pct"] == 50.0
    assert ledger["summary"]["audited_daytrade_count"] == 1
    assert ledger["summary"]["daytrade_win_rate_pct"] == 100.0
    assert ledger["latest_candidates"]["source"] == "postmarket_candidates"
    assert ledger["latest_candidates"]["swing"][0]["code"] == "2344"
    assert ledger["latest_candidates"]["swing"][0]["score"] == 1.25
    assert ledger["oos_reference"]["primary_swing"]["net_cagr_pct"] == 0.48
    # Mark-to-market uses latest snapshot price (106.0 vs 100.0 entry = +6.0% gross)
    pos_2344 = next(p for p in ledger["active_positions"] if p["code"] == "2344")
    assert pos_2344["latest_price"] == 106.0
    assert pos_2344["gross_return_pct"] == 6.0


def test_fallback_ohlc_extraction_for_archived_reports(tmp_path: Path) -> None:
    pre_dir = tmp_path / "pre"
    post_dir = tmp_path / "post"
    (pre_dir / "2026-12-02").mkdir(parents=True)
    (post_dir / "2026-12-02").mkdir(parents=True)

    (pre_dir / "2026-12-02" / "watchlist_2026-12-02.json").write_text(
        json.dumps({"date": "2026-12-02", "swing": ["1802"], "daytrade": []}),
        encoding="utf-8",
    )
    (post_dir / "2026-12-02" / "twse_close_facts_2026-12-02.json").write_text(
        json.dumps(
            {
                "twse_fmtqik": {"latest": {"date": "2026-12-02", "taiex_close": 41252.01}},
                "twse_mi_index": {
                    "watchlist_official_ohlc": {
                        "1802": {"code": "1802", "name": "台玻", "open": 70.0, "high": 72.0, "low": 69.0, "close": 71.4}
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    ledger = bpl.build_paper_ledger(
        premarket_dir=pre_dir,
        postmarket_dir=post_dir,
        snapshot_path=tmp_path / "missing.json",
    )
    assert ledger["summary"]["audited_swing_count"] == 1
    assert ledger["daily_audit_logs"][0]["source"] == "close_facts_ohlc"
    assert ledger["daily_audit_logs"][0]["open_to_close_ret_pct"] == 2.0
    assert ledger["daily_audit_logs"][0]["verdict"] == "收盤站穩"
