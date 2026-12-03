"""Unit tests for scripts/archive_tdcc_weekly.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import archive_tdcc_weekly as tdcc  # noqa: E402

SAMPLE_CSV_W1 = """資料日期,證券代號,持股分級,人數,股數,占集保庫存數比例%
20261120,2330  ,1,2700000,330000000,1.27
20261120,2330  ,12,580,280000000,1.08
20261120,2330  ,13,340,235000000,0.90
20261120,2330  ,14,220,195000000,0.75
20261120,2330  ,15,1450,21700000000,83.50
20261120,2330  ,17,3300000,25932370067,100.00
20261120,0050  ,15,10,10000000,50.00
20261120,0050  ,17,500000,20000000,100.00
"""

SAMPLE_CSV_W2 = """資料日期,證券代號,持股分級,人數,股數,占集保庫存數比例%
20261127,2330  ,1,2788390,332366639,1.28
20261127,2330  ,12,584,282892956,1.09
20261127,2330  ,13,344,238468856,0.91
20261127,2330  ,14,220,197539731,0.76
20261127,2330  ,15,1464,21808829716,84.09
20261127,2330  ,17,3381152,25932370067,100.00
"""


def test_parse_and_archive_two_weeks_with_immutability(tmp_path: Path) -> None:
    out_dir = tmp_path / "tdcc"

    # Week 1 (Friday 2026-11-20 -> PIT effective Monday 2026-11-23)
    r1 = tdcc.archive_tdcc_snapshot(SAMPLE_CSV_W1, out_dir=out_dir)
    assert r1["data_date"] == "20261120"
    assert r1["pit_effective_date"] == "2026-11-23"
    assert r1["created_new"] is True
    assert r1["stock_count"] == 2

    w1_path = out_dir / "tdcc_20261120.json"
    w1_before = w1_path.read_text(encoding="utf-8")

    # Re-running same week without --force must NOT overwrite immutable archive
    r1_dup = tdcc.archive_tdcc_snapshot(SAMPLE_CSV_W1, out_dir=out_dir)
    assert r1_dup["created_new"] is False
    assert w1_path.read_text(encoding="utf-8") == w1_before

    # Week 2 (Friday 2026-11-27 -> PIT effective Monday 2026-11-30)
    r2 = tdcc.archive_tdcc_snapshot(SAMPLE_CSV_W2, out_dir=out_dir)
    assert r2["data_date"] == "20261127"
    assert r2["pit_effective_date"] == "2026-11-30"
    assert r2["created_new"] is True
    assert r2["archived_weeks_count"] == 2

    w2_obj = json.loads((out_dir / "tdcc_20261127.json").read_text(encoding="utf-8"))
    s2330 = w2_obj["stocks"]["2330"]
    assert s2330["total_holders"] == 3381152
    assert s2330["whale_400_pct"] == 86.85
    assert s2330["whale_1000_pct"] == 84.09

    # latest.json computes exact week-over-week whale_400 delta: 86.85 - 86.23 = +0.62pp
    latest = json.loads((out_dir / "latest.json").read_text(encoding="utf-8"))
    assert latest["prev_data_date"] == "20261120"
    assert latest["archived_weeks_count"] == 2
    assert latest["top_whale_400_inflow_20"][0]["code"] == "2330"
    assert latest["top_whale_400_inflow_20"][0]["whale_400_diff_pp"] == 0.62
    assert latest["top_whale_400_inflow_20"][0]["whale_1000_diff_pp"] == 0.59

    # index.json lists both weeks chronologically
    idx = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
    assert [w["data_date"] for w in idx["weeks"]] == ["20261120", "20261127"]
