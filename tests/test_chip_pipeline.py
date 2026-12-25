"""Pure-offline unit tests for the M2 main-force & major-holder chip data pipeline.

Covers:
- scripts/archive_tdcc_weekly.py (multi-week whale accumulation, streak, anomaly/ETF guard)
- scripts/fetch_twse_snapshot.py (active main-force excluding dealer_hedge, MI_MARGN,
  rolling 5D/10D chip_history.json, raw.CHIP_ACCUM, meta.top_smart_money_5)
- scripts/build_paper_ledger.py (optional chip metadata passthrough on candidates)
- scripts/notify_telegram.py (concise top_smart_money_5 formatting & graceful omission)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import archive_tdcc_weekly as tdcc  # noqa: E402
import build_paper_ledger as bpl  # noqa: E402
import fetch_twse_snapshot as fts  # noqa: E402
import notify_telegram as nt  # noqa: E402

TWSE_T86_19_FIELDS = [
    "證券代號",
    "證券名稱",
    "外陸資買進股數(不含外資自營商)",
    "外陸資賣出股數(不含外資自營商)",
    "外陸資買賣超股數(不含外資自營商)",
    "外資自營商買進股數",
    "外資自營商賣出股數",
    "外資自營商買賣超股數",
    "投信買進股數",
    "投信賣出股數",
    "投信買賣超股數",
    "自營商買賣超股數",
    "自營商買進股數(自行買賣)",
    "自營商賣出股數(自行買賣)",
    "自營商買賣超股數(自行買賣)",
    "自營商買進股數(避險)",
    "自營商賣出股數(避險)",
    "自營商買賣超股數(避險)",
    "三大法人買賣超股數",
]


def _tdcc_csv_from_specs(
    data_date: str,
    specs: list[dict[str, object]],
) -> str:
    lines = ["資料日期,證券代號,持股分級,人數,股數,占集保庫存數比例%"]
    for sp in specs:
        code = str(sp["code"])
        ret_h = int(sp.get("ret_h", 1000))
        ret_sh = int(sp.get("ret_sh", 10_000_000))
        ret_pct = float(sp.get("ret_pct", 10.0))
        w400_only_h = int(sp.get("w400_only_h", 50))
        w400_only_sh = int(sp.get("w400_only_sh", 5_000_000))
        w400_only_pct = float(sp.get("w400_only_pct", 5.0))
        w1000_h = int(sp.get("w1000_h", 100))
        w1000_sh = int(sp.get("w1000_sh", 50_000_000))
        w1000_pct = float(sp.get("w1000_pct", 50.0))
        total_h = int(sp.get("total_h", 5000))
        total_sh = int(sp.get("total_sh", 100_000_000))

        lines.append(f"{data_date},{code},1,{ret_h},{ret_sh},{ret_pct:.2f}")
        lines.append(f"{data_date},{code},12,{w400_only_h},{w400_only_sh},{w400_only_pct:.2f}")
        lines.append(f"{data_date},{code},15,{w1000_h},{w1000_sh},{w1000_pct:.2f}")
        lines.append(f"{data_date},{code},17,{total_h},{total_sh},100.00")
    return "\n".join(lines) + "\n"


def test_tdcc_common_stock_and_anomaly_helpers() -> None:
    assert tdcc.is_common_stock("2330") is True
    assert tdcc.is_common_stock("6670") is True
    assert tdcc.is_common_stock("0055") is False
    assert tdcc.is_common_stock("0050") is False
    assert tdcc.is_common_stock("9105") is False
    assert tdcc.is_common_stock("2330A") is False

    normal_base = {"total_holders": 5000, "total_shares": 100_000_000, "whale_400_pct": 55.0}
    normal_cur = {"total_holders": 4900, "total_shares": 100_000_000, "whale_400_pct": 56.5}
    assert tdcc.is_tdcc_anomaly(normal_cur, normal_base) is False

    # 2431 / 3117 restructuring: total_holders collapses to 1 and whale_400_pct == 100.0
    assert tdcc.is_tdcc_anomaly({"total_holders": 1, "total_shares": 50_000_000, "whale_400_pct": 100.0}, normal_base) is True
    # base total_holders < 100
    assert tdcc.is_tdcc_anomaly(normal_cur, {"total_holders": 80, "total_shares": 100_000_000, "whale_400_pct": 55.0}) is True
    # whale_400_pct >= 99.5
    assert tdcc.is_tdcc_anomaly({"total_holders": 500, "total_shares": 100_000_000, "whale_400_pct": 99.5}, normal_base) is True
    # Capital reduction / share swap > 25% share count jump
    assert tdcc.is_tdcc_anomaly({"total_holders": 5000, "total_shares": 60_000_000, "whale_400_pct": 60.0}, normal_base) is True


def test_tdcc_multiweek_accumulation_streak_and_anomaly_filtering(tmp_path: Path) -> None:
    out_dir = tmp_path / "tdcc"

    # Archive 5 weeks to confirm window caps at latest 4 weeks (W2..W5)
    weeks_specs = [
        (
            "20261113",
            [
                # 2330: W1 baseline (outside 4-week window once W5 is archived)
                {"code": "2330", "ret_pct": 15.0, "w400_only_pct": 5.0, "w400_only_sh": 5_000_000, "w1000_pct": 50.0, "w1000_sh": 50_000_000, "total_h": 6000, "total_sh": 100_000_000},
            ],
        ),
        (
            "20261120",
            [
                # 2330: W2 base (w400=56.0%, w1000=51.0%, ret=14.0%, holders=5800)
                {"code": "2330", "ret_pct": 14.0, "w400_only_pct": 5.0, "w400_only_sh": 5_000_000, "w1000_pct": 51.0, "w1000_sh": 51_000_000, "total_h": 5800, "total_sh": 100_000_000},
                # 2317: flat then up -> streak 1
                {"code": "2317", "ret_pct": 20.0, "w400_only_pct": 5.0, "w400_only_sh": 5_000_000, "w1000_pct": 40.0, "w1000_sh": 40_000_000, "total_h": 8000, "total_sh": 100_000_000},
                # 2431: corporate-action anomaly in W5
                {"code": "2431", "ret_pct": 30.0, "w400_only_pct": 5.0, "w400_only_sh": 5_000_000, "w1000_pct": 37.9, "w1000_sh": 37_900_000, "total_h": 45854, "total_sh": 100_000_000},
                # 3117: restructuring anomaly in W5
                {"code": "3117", "ret_pct": 25.0, "w400_only_pct": 8.0, "w400_only_sh": 8_000_000, "w1000_pct": 40.21, "w1000_sh": 40_210_000, "total_h": 1631, "total_sh": 100_000_000},
                # 0055: ETF (non-common stock, should not pollute top_whale_400_inflow_20)
                {"code": "0055", "ret_pct": 20.0, "w400_only_pct": 4.0, "w400_only_sh": 4_000_000, "w1000_pct": 40.0, "w1000_sh": 40_000_000, "total_h": 22716, "total_sh": 100_000_000},
                # 9105: TDR (non-common stock)
                {"code": "9105", "ret_pct": 20.0, "w400_only_pct": 4.0, "w400_only_sh": 4_000_000, "w1000_pct": 35.0, "w1000_sh": 35_000_000, "total_h": 4000, "total_sh": 100_000_000},
            ],
        ),
        (
            "20261127",
            [
                {"code": "2330", "ret_pct": 13.5, "w400_only_pct": 5.5, "w400_only_sh": 5_500_000, "w1000_pct": 51.5, "w1000_sh": 51_500_000, "total_h": 5700, "total_sh": 100_000_000},
                {"code": "2317", "ret_pct": 20.0, "w400_only_pct": 5.0, "w400_only_sh": 5_000_000, "w1000_pct": 40.0, "w1000_sh": 40_000_000, "total_h": 8000, "total_sh": 100_000_000},
                {"code": "2431", "ret_pct": 30.0, "w400_only_pct": 5.0, "w400_only_sh": 5_000_000, "w1000_pct": 37.9, "w1000_sh": 37_900_000, "total_h": 45854, "total_sh": 100_000_000},
                {"code": "3117", "ret_pct": 25.0, "w400_only_pct": 8.0, "w400_only_sh": 8_000_000, "w1000_pct": 40.21, "w1000_sh": 40_210_000, "total_h": 1631, "total_sh": 100_000_000},
                {"code": "0055", "ret_pct": 19.0, "w400_only_pct": 4.5, "w400_only_sh": 4_500_000, "w1000_pct": 42.0, "w1000_sh": 42_000_000, "total_h": 22800, "total_sh": 100_000_000},
                {"code": "9105", "ret_pct": 19.0, "w400_only_pct": 5.0, "w400_only_sh": 5_000_000, "w1000_pct": 36.0, "w1000_sh": 36_000_000, "total_h": 3950, "total_sh": 100_000_000},
            ],
        ),
        (
            "20261204",
            [
                {"code": "2330", "ret_pct": 13.0, "w400_only_pct": 5.5, "w400_only_sh": 5_500_000, "w1000_pct": 52.5, "w1000_sh": 52_500_000, "total_h": 5600, "total_sh": 100_000_000},
                {"code": "2317", "ret_pct": 20.5, "w400_only_pct": 4.8, "w400_only_sh": 4_800_000, "w1000_pct": 39.7, "w1000_sh": 39_700_000, "total_h": 8100, "total_sh": 100_000_000},
                {"code": "2431", "ret_pct": 30.0, "w400_only_pct": 5.0, "w400_only_sh": 5_000_000, "w1000_pct": 37.9, "w1000_sh": 37_900_000, "total_h": 45854, "total_sh": 100_000_000},
                {"code": "3117", "ret_pct": 25.0, "w400_only_pct": 8.0, "w400_only_sh": 8_000_000, "w1000_pct": 40.21, "w1000_sh": 40_210_000, "total_h": 1631, "total_sh": 100_000_000},
                {"code": "0055", "ret_pct": 18.0, "w400_only_pct": 4.5, "w400_only_sh": 4_500_000, "w1000_pct": 44.0, "w1000_sh": 44_000_000, "total_h": 22900, "total_sh": 100_000_000},
                {"code": "9105", "ret_pct": 18.0, "w400_only_pct": 6.0, "w400_only_sh": 6_000_000, "w1000_pct": 38.0, "w1000_sh": 38_000_000, "total_h": 3900, "total_sh": 100_000_000},
            ],
        ),
        (
            "20261211",
            [
                # 2330: 3 consecutive increases (W2->W3->W4->W5): w400=59.2%, w1000=53.2%, cum=+3.2pp, +3200 lots
                {"code": "2330", "ret_pct": 12.2, "w400_only_pct": 6.0, "w400_only_sh": 6_000_000, "w1000_pct": 53.2, "w1000_sh": 53_200_000, "total_h": 5450, "total_sh": 100_000_000},
                # 2317: drops in W4, increases in W5 -> streak_w == 1
                {"code": "2317", "ret_pct": 19.5, "w400_only_pct": 5.0, "w400_only_sh": 5_000_000, "w1000_pct": 40.5, "w1000_sh": 40_500_000, "total_h": 7950, "total_sh": 100_000_000},
                # 2431: M&A collapse to 1 holder, 100% whale
                {"code": "2431", "ret_pct": 0.0, "w400_only_pct": 0.0, "w400_only_sh": 0, "w1000_pct": 100.0, "w1000_sh": 100_000_000, "total_h": 1, "total_sh": 100_000_000},
                # 3117: M&A collapse to 1 holder, 100% whale
                {"code": "3117", "ret_pct": 0.0, "w400_only_pct": 0.0, "w400_only_sh": 0, "w1000_pct": 100.0, "w1000_sh": 100_000_000, "total_h": 1, "total_sh": 100_000_000},
                # 0055: ETF big jump (+10.3pp 1w)
                {"code": "0055", "ret_pct": 12.0, "w400_only_pct": 4.8, "w400_only_sh": 4_800_000, "w1000_pct": 54.0, "w1000_sh": 54_000_000, "total_h": 23014, "total_sh": 100_000_000},
                # 9105: TDR big jump
                {"code": "9105", "ret_pct": 15.0, "w400_only_pct": 8.0, "w400_only_sh": 8_000_000, "w1000_pct": 45.0, "w1000_sh": 45_000_000, "total_h": 3800, "total_sh": 100_000_000},
            ],
        ),
    ]

    for date_ymd, specs in weeks_specs:
        tdcc.archive_tdcc_snapshot(_tdcc_csv_from_specs(date_ymd, specs), out_dir=out_dir)

    latest = json.loads((out_dir / "latest.json").read_text(encoding="utf-8"))
    assert latest["data_date"] == "20261211"
    assert latest["prev_data_date"] == "20261204"
    assert latest["base_data_date"] == "20261120"
    assert latest["weeks_window"] == 4
    assert latest["archived_weeks_count"] == 5

    by_code = latest["by_code"]
    s2330 = by_code["2330"]
    assert s2330["w400_pct"] == 59.2
    assert s2330["w400_1w_pp"] == 1.2
    assert s2330["w400_cum_pp"] == 3.2
    assert s2330["w400_cum_lots"] == 3200
    assert s2330["w1000_pct"] == 53.2
    assert s2330["w1000_cum_pp"] == 2.2
    assert s2330["w1000_cum_lots"] == 2200
    assert s2330["ret_lt50_pct"] == 12.2
    assert s2330["ret_lt50_cum_pp"] == -1.8
    assert s2330["holders"] == 5450
    assert s2330["holders_cum_diff"] == -350
    assert s2330["streak_w"] == 3
    assert s2330["weeks_window"] == 4
    assert s2330["is_anomaly"] is False

    assert by_code["2317"]["streak_w"] == 1
    assert by_code["2431"]["is_anomaly"] is True
    assert by_code["3117"]["is_anomaly"] is True
    assert by_code["0055"]["is_anomaly"] is False

    inflow_codes = [x["code"] for x in latest["top_whale_400_inflow_20"]]
    outflow_codes = [x["code"] for x in latest["top_whale_400_outflow_20"]]
    for forbidden in ("2431", "3117", "0055", "9105"):
        assert forbidden not in inflow_codes
        assert forbidden not in outflow_codes
    assert inflow_codes == ["2330", "2317"]


def _make_t86_row(
    code: str,
    name: str,
    f_ex_sh: int,
    f_self_sh: int,
    trust_sh: int,
    d_self_sh: int,
    d_hedge_sh: int,
) -> list[str]:
    dealer_tot = d_self_sh + d_hedge_sh
    inst_tot = f_ex_sh + f_self_sh + trust_sh + dealer_tot
    return [
        code,
        name,
        "0",
        "0",
        f"{f_ex_sh:,}",
        "0",
        "0",
        f"{f_self_sh:,}",
        "0",
        "0",
        f"{trust_sh:,}",
        f"{dealer_tot:,}",
        "0",
        "0",
        f"{d_self_sh:,}",
        "0",
        "0",
        f"{d_hedge_sh:,}",
        f"{inst_tot:,}",
    ]


def test_parse_t86_day_excludes_passive_dealer_hedge_from_main_force() -> None:
    t86_json = {
        "stat": "OK",
        "date": "20261218",
        "fields": TWSE_T86_19_FIELDS,
        "data": [
            # 2330: foreign +1200 lots (1000+200), trust +500 lots, dealer_self +300 lots, dealer_hedge -4000 lots
            _make_t86_row("2330", "台積電", 1_000_000, 200_000, 500_000, 300_000, -4_000_000),
            # 2454: foreign -300 lots, trust -200 lots, dealer_self +100 lots, dealer_hedge +5000 lots (warrant hedge trap!)
            _make_t86_row("2454", "聯發科", -300_000, 0, -200_000, 100_000, 5_000_000),
        ],
    }

    parsed = fts.parse_t86_day(t86_json)
    assert parsed["2330"]["f_lots"] == 1200
    assert parsed["2330"]["t_lots"] == 500
    assert parsed["2330"]["ds_lots"] == 300
    assert parsed["2330"]["dh_lots"] == -4000
    assert parsed["2330"]["mf_lots"] == 2000  # 1200 + 500 + 300 (excludes -4000 hedge)
    assert parsed["2330"]["inst_lots"] == -2000

    # 2454 has positive inst_lots (+4600) solely due to passive warrant hedging (+5000),
    # but active main-force is strictly negative (-400)!
    assert parsed["2454"]["mf_lots"] == -400
    assert parsed["2454"]["dh_lots"] == 5000
    assert parsed["2454"]["inst_lots"] == 4600


def test_parse_mi_margn_day_extracts_margin_balance_diff_ignoring_short_sale() -> None:
    margn_json = {
        "stat": "OK",
        "tables": [
            {"title": "信用交易統計", "fields": ["項目", "買進"], "data": [["融資(交易單位)", "100"]]},
            {
                "title": "融資融券彙總",
                "fields": [
                    "股票代號",
                    "股票名稱",
                    "買進",
                    "賣出",
                    "現金償還",
                    "前日餘額",
                    "今日餘額",
                    "限額",
                    "買進",
                    "賣出",
                    "現券償還",
                    "前日餘額",
                    "今日餘額",
                ],
                "data": [
                    ["2330", "台積電", "500", "800", "0", "20,000", "19,700", "500,000", "10", "5", "0", "100", "105"],
                    ["2317", "鴻海", "1,200", "400", "0", "50,000", "50,800", "500,000", "0", "0", "0", "200", "200"],
                ],
            },
        ],
    }

    parsed = fts.parse_mi_margn_day(margn_json)
    assert parsed["2330"] == -300  # 19700 - 20000 (margin contraction)
    assert parsed["2317"] == 800   # 50800 - 50000 (margin expansion)


def test_rolling_chip_history_5d_10d_streak_concentration_and_trimming(tmp_path: Path) -> None:
    history_path = tmp_path / "chip_history.json"

    # Seed 12 trading days; history must keep only latest 10 (day 03..day 12)
    new_days: dict[str, dict[str, dict[str, object]]] = {}
    # 2330 pattern over 12 days:
    # D01..D02 (trimmed): +1000 each
    # D03..D07 (older 5 of 10): +100 each (sum=500)
    # D08..D12 (latest 5): [-200, +400, +600, +800, +1000] -> mf_5d=2600, mf_10d=3100, buy_days_5d=4, streak=4
    mf_2330 = [1000, 1000, 100, 100, 100, 100, 100, -200, 400, 600, 800, 1000]
    mg_2330 = [0, 0, 10, 10, 10, 10, 10, -50, -60, -70, -80, -90]  # 5d sum = -350 (margin divergence!)
    vol_2330 = [10000] * 7 + [4000, 4000, 4000, 4000, 4000]  # 5d vol = 20000 -> conc = 2600/20000 = 13.0%

    for idx in range(12):
        iso = f"2026-12-{idx + 1:02d}"
        new_days[iso] = {
            "2330": {
                "mf_lots": mf_2330[idx],
                "inst_lots": mf_2330[idx] - 50,
                "f_lots": mf_2330[idx] - 100,
                "t_lots": 100,
                "ds_lots": 0,
                "dh_lots": -50,
                "mg_diff": mg_2330[idx],
                "vol_lots": vol_2330[idx],
                "close": 1050.0,
            }
        }

    result = fts.update_chip_history(
        history_path,
        new_days,
        updated_at="2026-12-12T18:00:00+08:00",
        max_days=10,
    )
    assert history_path.exists()
    assert len(result["dates"]) == 10
    assert result["dates"][0] == "2026-12-03"
    assert result["dates"][-1] == "2026-12-12"

    summary = result["summary"]
    assert summary["window_days"] == 10
    assert summary["as_of_date"] == "2026-12-12"

    s2330 = summary["by_code"]["2330"]
    assert s2330["mf_5d_lots"] == 2600
    assert s2330["mf_10d_lots"] == 3100
    assert s2330["mf_5d_conc_pct"] == 13.0
    assert s2330["mf_buy_days_5d"] == 4
    assert s2330["mf_streak_days"] == 4
    assert s2330["mg_5d_diff_lots"] == -350
    assert s2330["f_5d_lots"] == 2100
    assert s2330["t_5d_lots"] == 500
    assert s2330["days_count"] == 10


def test_top_smart_money_5_with_tdcc_resonance_and_fallback() -> None:
    chip_summary = {
        "window_days": 5,
        "as_of_date": "2026-12-18",
        "by_code": {
            "2330": {"mf_5d_lots": 5000, "mf_streak_days": 5, "mf_5d_conc_pct": 12.5},
            "2317": {"mf_5d_lots": 8000, "mf_streak_days": 3, "mf_5d_conc_pct": 9.0},
            "2431": {"mf_5d_lots": 9000, "mf_streak_days": 4, "mf_5d_conc_pct": 20.0},  # TDCC anomaly
            "0050": {"mf_5d_lots": 15000, "mf_streak_days": 5, "mf_5d_conc_pct": 30.0},  # ETF excluded
            "2603": {"mf_5d_lots": 3000, "mf_streak_days": 2, "mf_5d_conc_pct": 7.5},  # TDCC negative
            "2454": {"mf_5d_lots": -1000, "mf_streak_days": 0, "mf_5d_conc_pct": -3.0},  # MF negative
        },
    }
    tdcc_latest = {
        "by_code": {
            "2330": {"w400_cum_pp": 1.25, "w400_cum_lots": 3200, "is_anomaly": False},
            "2317": {"w400_cum_pp": 0.45, "w400_cum_lots": 1500, "is_anomaly": False},
            "2431": {"w400_cum_pp": 57.10, "w400_cum_lots": 50000, "is_anomaly": True},
            "2603": {"w400_cum_pp": -0.80, "w400_cum_lots": -1200, "is_anomaly": False},
        }
    }
    names = {"2330": "台積電", "2317": "鴻海", "2431": "聯昌", "0050": "元大台灣50", "2603": "長榮"}

    top_resonant = fts.compute_top_smart_money_5(chip_summary, tdcc_latest, names)
    assert [x["code"] for x in top_resonant] == ["2317", "2330"]
    assert top_resonant[0]["w400_cum_pp"] == 0.45
    assert top_resonant[1]["w400_cum_lots"] == 3200

    # Fallback when TDCC is absent: top common stocks by mf_5d_lots > 0 (still excludes ETF 0050 & negative 2454)
    top_fallback = fts.compute_top_smart_money_5(chip_summary, None, names)
    assert [x["code"] for x in top_fallback] == ["2431", "2317", "2330", "2603"]
    assert top_fallback[0]["w400_cum_pp"] is None


def test_build_paper_ledger_passes_through_optional_chip_metadata(tmp_path: Path) -> None:
    pre_dir = tmp_path / "pre"
    post_dir = tmp_path / "post"
    (pre_dir / "2026-12-18").mkdir(parents=True)
    (post_dir / "2026-12-18").mkdir(parents=True)

    (pre_dir / "2026-12-18" / "watchlist_2026-12-18.json").write_text(
        json.dumps({"date": "2026-12-18", "swing": ["2330"], "daytrade": ["2317"]}),
        encoding="utf-8",
    )
    (post_dir / "2026-12-18" / "postmarket_candidates_2026-12-18.json").write_text(
        json.dumps(
            {
                "regime": {"mode": "risk_on"},
                "swing_candidates": [
                    {
                        "code": "2330",
                        "name": "台積電",
                        "close": 1050.0,
                        "score": 1.68,
                        "main_force_5d_lots": 5200,
                        "main_force_streak_days": 4,
                        "whale_400_cum_diff_pp": 1.35,
                        "whale_400_cum_lots": 3400,
                    },
                    {
                        "code": "2308",
                        "name": "台達電",
                        "close": 410.0,
                        "score": 1.12,
                        # No chip metadata -> must remain absent without breaking schema
                    },
                ],
                "daytrade_candidates": [
                    {
                        "code": "2317",
                        "name": "鴻海",
                        "close": 215.0,
                        "score": 0.95,
                        "main_force_5d_lots": 8100,
                        "main_force_streak_days": 3,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = bpl.build_paper_ledger(
        premarket_dir=pre_dir,
        postmarket_dir=post_dir,
        snapshot_path=tmp_path / "missing_snapshot.json",
    )
    sw = ledger["latest_candidates"]["swing"]
    dt = ledger["latest_candidates"]["daytrade"]

    assert sw[0]["code"] == "2330"
    assert sw[0]["main_force_5d_lots"] == 5200
    assert sw[0]["main_force_streak_days"] == 4
    assert sw[0]["whale_400_cum_diff_pp"] == 1.35
    assert sw[0]["whale_400_cum_lots"] == 3400

    assert sw[1]["code"] == "2308"
    assert "main_force_5d_lots" not in sw[1]
    assert "whale_400_cum_diff_pp" not in sw[1]

    assert dt[0]["code"] == "2317"
    assert dt[0]["main_force_5d_lots"] == 8100
    assert dt[0]["main_force_streak_days"] == 3
    assert "whale_400_cum_lots" not in dt[0]


def test_notify_telegram_formats_top_smart_money_5_and_omits_when_absent() -> None:
    base_meta = {
        "session_label": "盤後 18:00",
        "updated_at_taipei": "2026-12-18 18:25 Asia/Taipei",
        "trade_date": "115/12/18",
        "t86_date": "20261218",
        "taiex": "23,500.00",
        "taiex_change": "+120.00",
        "trade_value_billion_twd": 3800.0,
        "stock_count": 1405,
        "endpoint_counts": {
            "STOCK_DAY_ALL": 1405,
            "BWIBBU_ALL": 1091,
            "STOCK_DAY_AVG_ALL": 30887,
            "FMTQIK": 14,
            "MI_INDEX": 270,
            "T86": 1352,
            "TPEX_QUOTES": 1024,
            "TPEX_PERATIO": 899,
        },
        "top_both_buy_5": [],
    }

    msg_without = nt.build_message(base_meta, "https://example.com")
    assert "主力＋大戶累積買進焦點" not in msg_without

    meta_with = {
        **base_meta,
        "top_smart_money_5": [
            {
                "code": "2330",
                "name": "台積電",
                "mf_5d_lots": 5200,
                "mf_streak_days": 4,
                "mf_5d_conc_pct": 12.5,
                "w400_cum_pp": 1.35,
                "w400_cum_lots": 3400,
            },
            {
                "code": "2317",
                "name": "鴻海",
                "mf_5d_lots": 3100,
                "mf_streak_days": 0,
                "mf_5d_conc_pct": 8.0,
                "w400_cum_pp": None,
                "w400_cum_lots": None,
            },
        ],
    }
    msg_with = nt.build_message(meta_with, "https://example.com")
    assert "主力＋大戶累積買進焦點（Top 5）" in msg_with
    assert "• 2330 台積電｜主力5日 +5,200 張（連4買）｜大戶 +1.35pp" in msg_with
    assert "• 2317 鴻海｜主力5日 +3,100 張" in msg_with
    assert "None" not in msg_with


def test_sync_chip_history_reuses_cached_dates_and_integrates_with_meta(tmp_path: Path) -> None:
    from unittest import mock

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)

    # Pre-seed 9 cached dates so only 1 new day (today) is needed -> 0 backfill T86 fetches!
    cached_days = {
        f"2026-12-{d:02d}": {
            "2330": {
                "mf_lots": 500,
                "inst_lots": 500,
                "f_lots": 400,
                "t_lots": 100,
                "ds_lots": 0,
                "dh_lots": 0,
                "mg_diff": -20,
                "vol_lots": 5000,
                "close": 1000.0,
            }
        }
        for d in range(1, 10)
    }
    fts.update_chip_history(
        data_dir / "chip_history.json",
        cached_days,
        updated_at="2026-12-09T18:00:00+08:00",
        max_days=10,
    )

    raw = {
        "STOCK_DAY_ALL": [{"Code": "2330", "Name": "台積電", "TradeVolume": "10,000,000", "ClosingPrice": "1050.00"}],
        "BWIBBU_ALL": [],
        "STOCK_DAY_AVG_ALL": [],
        "FMTQIK": [{"Date": "115/12/10", "TAIEX": "23,500", "Change": "+100", "TradeValue": "350000000000"}],
        "MI_INDEX": [],
        "T86": {
            "stat": "OK",
            "date": "20261210",
            "fields": TWSE_T86_19_FIELDS,
            "data": [_make_t86_row("2330", "台積電", 1_000_000, 0, 200_000, 100_000, -500_000)],
        },
        "TPEX_QUOTES": [],
        "TPEX_PERATIO": [],
    }
    margn_today = {
        "stat": "OK",
        "fields": ["股票代號", "股票名稱", "前日餘額", "今日餘額"],
        "data": [["2330", "台積電", "20000", "19900"]],
    }

    with (
        mock.patch.object(fts, "fetch_mi_margn_for_date", return_value=margn_today) as mock_margn,
        mock.patch.object(fts, "fetch_t86_for_date") as mock_hist_t86,
    ):
        summary = fts.sync_chip_history(
            raw,
            data_dir,
            "2026-12-10T18:00:00+08:00",
            max_days=10,
            backfill_sleep=0.0,
            enable_network_backfill=True,
        )

    mock_margn.assert_called_once_with("20261210")
    mock_hist_t86.assert_not_called()  # 9 cached + 1 today == 10 -> no redundant backfill!
    assert summary["window_days"] == 10
    assert summary["as_of_date"] == "2026-12-10"
    assert summary["by_code"]["2330"]["mf_5d_lots"] == 500 * 4 + 1300
    assert summary["by_code"]["2330"]["mg_5d_diff_lots"] == -20 * 4 - 100

    raw["CHIP_ACCUM"] = summary
    tdcc_latest = {"by_code": {"2330": {"w400_cum_pp": 0.95, "w400_cum_lots": 2100, "is_anomaly": False}}}
    meta = fts.compute_pulse_meta(raw, "postmarket", "2026-12-10 18:00 Asia/Taipei", tdcc_latest=tdcc_latest)
    assert len(meta["top_smart_money_5"]) == 1
    assert meta["top_smart_money_5"][0]["code"] == "2330"
    assert meta["top_smart_money_5"][0]["mf_5d_lots"] == 3300
    assert meta["top_smart_money_5"][0]["w400_cum_pp"] == 0.95

