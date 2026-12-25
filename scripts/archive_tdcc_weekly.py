#!/usr/bin/env python3
"""每週自動歸檔 TDCC 集保戶股權分散表（OpenData 1-5），累積無前視歷史大戶籌碼資料庫。

資料來源：臺灣集中保管結算所（TDCC）OpenData `https://opendata.tdcc.com.tw/getOD.ashx?id=1-5`
分級定義（TDCC 官方 17 級）：
- 1..8   : 1 股 ～ 50,000 股（< 50 張，散戶參考口徑）
- 12..15 : 400,001 股以上（>= 400 張大戶）
- 15     : 1,000,001 股以上（>= 1,000 張超級大戶）
- 17     : 合計（總股東人數、總集保股數）

無前視與不可變歸檔原則：
1. 檔名嚴格依據 CSV 內部官方 `資料日期`（YYYYMMDD）命名為 `public/data/tdcc/tdcc_<YYYYMMDD>.json`。
2. 既已歸檔之歷史週檔預設不可覆寫（Immutable Point-in-Time），避免事後回填汙染。
3. 同步維護 `public/data/tdcc/index.json`（歷史週次索引）與 `public/data/tdcc/latest.json`
   （最新一週摘要與相對前一歸檔週的大戶持股增減 Top 20）。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

TAIPEI_TZ = timezone(timedelta(hours=8))
TDCC_OD_URL = "https://opendata.tdcc.com.tw/getOD.ashx?id=1-5"

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = ROOT / "public" / "data" / "tdcc"

WHALE_400_LEVELS = {12, 13, 14, 15}
WHALE_1000_LEVELS = {15}
RETAIL_LT50_LEVELS = {1, 2, 3, 4, 5, 6, 7, 8}
STOCK_CODE_RE = re.compile(r"^\d{4}$")
COMMON_STOCK_RE = re.compile(r"^[1-9]\d{3}$")
DATE_YMD_RE = re.compile(r"^\d{8}$")
DEFAULT_CUM_WEEKS = 4


def _safe_int(val: Any) -> int:
    s = str(val or "").strip().replace(",", "")
    if not s or s in {"-", "--", "N/A"}:
        return 0
    try:
        return int(float(s))
    except ValueError:
        return 0


def _safe_float(val: Any) -> float:
    s = str(val or "").strip().replace(",", "").replace("%", "")
    if not s or s in {"-", "--", "N/A"}:
        return 0.0
    try:
        v = float(s)
        return v if v == v else 0.0
    except ValueError:
        return 0.0


def fetch_tdcc_csv(url: str = TDCC_OD_URL, timeout: int = 45) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "TWSE-Pulse-TDCC-Archive/1.0"},
        method="GET",
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read().decode("utf-8-sig", errors="replace")


def parse_tdcc_csv(csv_text: str) -> tuple[str, dict[str, dict[str, Any]]]:
    """解析 TDCC OpenData 1-5 CSV，回傳 (官方資料日期 YYYYMMDD, {code: metrics})。"""
    reader = csv.reader(io.StringIO(csv_text))
    header = next(reader, None)
    if not header or len(header) < 6:
        raise ValueError("TDCC CSV 格式異常：缺少表頭欄位")

    data_date = ""
    raw_by_code: dict[str, dict[int, tuple[int, int, float]]] = {}

    for row in reader:
        if len(row) < 6:
            continue
        d_raw = row[0].strip()
        if not data_date and DATE_YMD_RE.match(d_raw):
            data_date = d_raw
        code = row[1].strip()
        if not STOCK_CODE_RE.match(code):
            continue
        level = _safe_int(row[2])
        if level <= 0:
            continue
        holders = _safe_int(row[3])
        shares = _safe_int(row[4])
        pct = _safe_float(row[5])
        raw_by_code.setdefault(code, {})[level] = (holders, shares, pct)

    if not data_date:
        raise ValueError("TDCC CSV 中未找到有效資料日期 (YYYYMMDD)")

    stocks: dict[str, dict[str, Any]] = {}
    for code in sorted(raw_by_code.keys()):
        lvl_map = raw_by_code[code]
        if 17 in lvl_map:
            total_holders, total_shares, _ = lvl_map[17]
        else:
            total_holders = sum(lvl_map[l][0] for l in range(1, 16) if l in lvl_map)
            total_shares = sum(lvl_map[l][1] for l in range(1, 16) if l in lvl_map)

        if total_shares <= 0 and total_holders <= 0:
            continue

        w400_holders = sum(lvl_map[l][0] for l in WHALE_400_LEVELS if l in lvl_map)
        w400_shares = sum(lvl_map[l][1] for l in WHALE_400_LEVELS if l in lvl_map)
        w400_pct = round(sum(lvl_map[l][2] for l in WHALE_400_LEVELS if l in lvl_map), 2)

        w1000_holders = sum(lvl_map[l][0] for l in WHALE_1000_LEVELS if l in lvl_map)
        w1000_shares = sum(lvl_map[l][1] for l in WHALE_1000_LEVELS if l in lvl_map)
        w1000_pct = round(sum(lvl_map[l][2] for l in WHALE_1000_LEVELS if l in lvl_map), 2)

        ret_holders = sum(lvl_map[l][0] for l in RETAIL_LT50_LEVELS if l in lvl_map)
        ret_pct = round(sum(lvl_map[l][2] for l in RETAIL_LT50_LEVELS if l in lvl_map), 2)

        stocks[code] = {
            "total_holders": total_holders,
            "total_shares": total_shares,
            "whale_400_pct": w400_pct,
            "whale_400_holders": w400_holders,
            "whale_400_shares": w400_shares,
            "whale_1000_pct": w1000_pct,
            "whale_1000_holders": w1000_holders,
            "whale_1000_shares": w1000_shares,
            "retail_lt50_pct": ret_pct,
            "retail_lt50_holders": ret_holders,
        }

    return data_date, stocks


def _next_effective_iso(data_date_ymd: str) -> str:
    """TDCC 週資料於週五晚間公布，嚴格無前視生效日為次週一（或下一個日曆日 +3 天內之週一）。"""
    dt = datetime.strptime(data_date_ymd, "%Y%m%d")
    # 往後找第一個週一（若資料日期為週五 weekday=4 -> +3 天；週六 -> +2 天；週四 -> +4 天）
    days_to_mon = (7 - dt.weekday()) % 7
    if days_to_mon == 0:
        days_to_mon = 1
    return (dt + timedelta(days=days_to_mon)).strftime("%Y-%m-%d")


def is_common_stock(code: str) -> bool:
    """判斷是否為一般上市櫃普通股（4 碼 1000-9999，排除 00xx ETF 與 91xx TDR）。"""
    c = str(code or "").strip()
    return bool(COMMON_STOCK_RE.match(c)) and not c.startswith("91")


def is_tdcc_anomaly(cur: dict[str, Any], base: dict[str, Any] | None = None) -> bool:
    """偵測減資、換股、下市合併或極端股東集中等非交易性集保異動。"""
    if int(cur.get("total_holders", 0)) < 100:
        return True
    if float(cur.get("whale_400_pct", 0.0)) >= 99.5:
        return True
    if base is not None:
        if int(base.get("total_holders", 0)) < 100:
            return True
        base_shares = int(base.get("total_shares", 0))
        cur_shares = int(cur.get("total_shares", 0))
        if abs(cur_shares - base_shares) / max(base_shares, 1) > 0.25:
            return True
    return False


def build_tdcc_latest_summary(
    archived_weeks: list[dict[str, Any]],
    *,
    archived_weeks_count: int | None = None,
    max_weeks: int = DEFAULT_CUM_WEEKS,
) -> dict[str, Any]:
    """依最近最多 max_weeks 週歸檔計算多週大戶累積買進摘要與過濾後 Top 20。"""
    if not archived_weeks:
        raise ValueError("archived_weeks 不可為空")

    window_objs = archived_weeks[-max(1, int(max_weeks)) :]
    latest_obj = window_objs[-1]
    base_obj = window_objs[0]
    prev_obj = window_objs[-2] if len(window_objs) >= 2 else None

    latest_stocks: dict[str, dict[str, Any]] = latest_obj.get("stocks") or {}
    prev_stocks: dict[str, dict[str, Any]] = (prev_obj.get("stocks") or {}) if prev_obj else {}
    prev_date: str | None = prev_obj.get("data_date") if prev_obj else None
    base_date: str | None = base_obj.get("data_date")
    window_len = len(window_objs)

    by_code: dict[str, dict[str, Any]] = {}
    deltas: list[dict[str, Any]] = []

    for code in sorted(latest_stocks.keys()):
        cur = latest_stocks[code]
        prv = prev_stocks.get(code) if prev_obj else None

        # 尋找該檔在視窗內最早出現之週次作為累積基準
        stock_series: list[dict[str, Any]] = []
        for w in window_objs:
            s_entry = (w.get("stocks") or {}).get(code)
            if s_entry is not None:
                stock_series.append(s_entry)
        stock_base = stock_series[0] if stock_series else cur
        stock_weeks_window = len(stock_series) if stock_series else 1

        w400_pct = round(float(cur.get("whale_400_pct", 0.0)), 2)
        w400_1w_pp = (
            round(w400_pct - float(prv.get("whale_400_pct", 0.0)), 2) if prv is not None else 0.0
        )
        w400_cum_pp = round(w400_pct - float(stock_base.get("whale_400_pct", 0.0)), 2)
        w400_cum_lots = round(
            (int(cur.get("whale_400_shares", 0)) - int(stock_base.get("whale_400_shares", 0))) / 1000.0
        )

        w1000_pct = round(float(cur.get("whale_1000_pct", 0.0)), 2)
        w1000_cum_pp = round(w1000_pct - float(stock_base.get("whale_1000_pct", 0.0)), 2)
        w1000_cum_lots = round(
            (int(cur.get("whale_1000_shares", 0)) - int(stock_base.get("whale_1000_shares", 0))) / 1000.0
        )

        ret_lt50_pct = round(float(cur.get("retail_lt50_pct", 0.0)), 2)
        ret_lt50_cum_pp = round(ret_lt50_pct - float(stock_base.get("retail_lt50_pct", 0.0)), 2)

        holders = int(cur.get("total_holders", 0))
        holders_cum_diff = int(holders - int(stock_base.get("total_holders", 0)))

        # 計算大戶 (400張+) 連續增加週數（從最新週往回檢查相鄰歸檔週）
        streak_w = 0
        for idx in range(len(window_objs) - 1, 0, -1):
            w_cur = (window_objs[idx].get("stocks") or {}).get(code)
            w_prev = (window_objs[idx - 1].get("stocks") or {}).get(code)
            if w_cur is None or w_prev is None:
                break
            if float(w_cur.get("whale_400_pct", 0.0)) > float(w_prev.get("whale_400_pct", 0.0)):
                streak_w += 1
            else:
                break

        anomaly = is_tdcc_anomaly(cur, stock_base if stock_weeks_window >= 2 else None) or (
            prv is not None and is_tdcc_anomaly(cur, prv)
        )

        by_code[code] = {
            "w400_pct": w400_pct,
            "w400_1w_pp": w400_1w_pp,
            "w400_cum_pp": w400_cum_pp,
            "w400_cum_lots": int(w400_cum_lots),
            "w1000_pct": w1000_pct,
            "w1000_cum_pp": w1000_cum_pp,
            "w1000_cum_lots": int(w1000_cum_lots),
            "ret_lt50_pct": ret_lt50_pct,
            "ret_lt50_cum_pp": ret_lt50_cum_pp,
            "holders": holders,
            "holders_cum_diff": holders_cum_diff,
            "streak_w": streak_w,
            "weeks_window": stock_weeks_window,
            "is_anomaly": anomaly,
        }

        if prv is not None and not anomaly and is_common_stock(code):
            d1000_1w = round(w1000_pct - float(prv.get("whale_1000_pct", 0.0)), 2)
            d_holders_1w = int(holders - int(prv.get("total_holders", 0)))
            deltas.append(
                {
                    "code": code,
                    "whale_400_pct": w400_pct,
                    "whale_400_diff_pp": w400_1w_pp,
                    "whale_400_cum_pp": w400_cum_pp,
                    "whale_400_cum_lots": int(w400_cum_lots),
                    "whale_1000_pct": w1000_pct,
                    "whale_1000_diff_pp": d1000_1w,
                    "total_holders": holders,
                    "holders_diff": d_holders_1w,
                    "streak_w": streak_w,
                }
            )

    deltas.sort(key=lambda x: (x["whale_400_diff_pp"], x["whale_1000_diff_pp"]), reverse=True)
    top_whale_inflow_20 = deltas[:20]
    top_whale_outflow_20 = (
        list(reversed(deltas[-20:])) if len(deltas) >= 20 else list(reversed(deltas))
    )

    return {
        "schema_version": "1.0",
        "source": "TDCC OpenData 1-5",
        "data_date": latest_obj.get("data_date"),
        "data_date_iso": latest_obj.get("data_date_iso"),
        "pit_effective_date": latest_obj.get("pit_effective_date"),
        "prev_data_date": prev_date,
        "base_data_date": base_date,
        "weeks_window": window_len,
        "archived_weeks_count": (
            archived_weeks_count if archived_weeks_count is not None else len(archived_weeks)
        ),
        "stock_count": len(latest_stocks),
        "top_whale_400_inflow_20": top_whale_inflow_20,
        "top_whale_400_outflow_20": top_whale_outflow_20,
        "by_code": by_code,
    }


def archive_tdcc_snapshot(
    csv_text: str,
    out_dir: Path = DEFAULT_OUT_DIR,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """將 TDCC 週資料寫入不可變歷史檔並更新 index.json 與 latest.json。"""
    data_date, stocks = parse_tdcc_csv(csv_text)
    out_dir.mkdir(parents=True, exist_ok=True)

    iso_date = f"{data_date[:4]}-{data_date[4:6]}-{data_date[6:8]}"
    pit_eff = _next_effective_iso(data_date)
    weekly_path = out_dir / f"tdcc_{data_date}.json"

    created_new = False
    if force or not weekly_path.exists():
        payload = {
            "schema_version": "1.0",
            "source": "TDCC OpenData 1-5",
            "source_url": TDCC_OD_URL,
            "data_date": data_date,
            "data_date_iso": iso_date,
            "pit_effective_date": pit_eff,
            "archived_at_taipei": datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M Asia/Taipei"),
            "stock_count": len(stocks),
            "stocks": stocks,
        }
        weekly_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        created_new = True

    # 重建 index.json（掃描所有已歸檔之 tdcc_YYYYMMDD.json）
    archived_files = sorted(
        p for p in out_dir.glob("tdcc_*.json") if re.match(r"^tdcc_\d{8}\.json$", p.name)
    )
    weeks_index: list[dict[str, Any]] = []
    for fp in archived_files:
        raw_bytes = fp.read_bytes()
        sha = hashlib.sha256(raw_bytes).hexdigest()[:16]
        obj = json.loads(raw_bytes.decode("utf-8"))
        weeks_index.append(
            {
                "data_date": obj.get("data_date"),
                "data_date_iso": obj.get("data_date_iso"),
                "pit_effective_date": obj.get("pit_effective_date"),
                "file": fp.name,
                "stock_count": obj.get("stock_count", len(obj.get("stocks") or {})),
                "sha256_16": sha,
            }
        )

    index_payload = {
        "schema_version": "1.0",
        "source": "TDCC OpenData 1-5",
        "updated_at_taipei": datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M Asia/Taipei"),
        "archived_weeks_count": len(weeks_index),
        "latest_data_date": weeks_index[-1]["data_date"] if weeks_index else None,
        "weeks": weeks_index,
    }
    (out_dir / "index.json").write_text(json.dumps(index_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # 掃描最近最多 4 週歸檔計算多週大戶累積買進摘要（含異常過濾與 by_code）
    window_files = archived_files[-DEFAULT_CUM_WEEKS:]
    window_objs = [json.loads(fp.read_text(encoding="utf-8")) for fp in window_files]
    latest_summary = build_tdcc_latest_summary(
        window_objs,
        archived_weeks_count=len(weeks_index),
        max_weeks=DEFAULT_CUM_WEEKS,
    )
    (out_dir / "latest.json").write_text(
        json.dumps(latest_summary, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    return {
        "data_date": data_date,
        "pit_effective_date": pit_eff,
        "stock_count": len(stocks),
        "created_new": created_new,
        "archived_weeks_count": len(weeks_index),
        "weekly_file": str(weekly_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="每週自動歸檔 TDCC 集保大戶股權分散表 (1-5)")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--csv-file", type=Path, default=None, help="本地測試用 CSV 路徑（選填）")
    parser.add_argument("--force", action="store_true", help="強制覆寫同日期已歸檔檔案")
    args = parser.parse_args()

    try:
        csv_text = (
            args.csv_file.read_text(encoding="utf-8-sig", errors="replace")
            if args.csv_file
            else fetch_tdcc_csv()
        )
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"⚠️ TDCC OpenData 暫時無法連線，略過本次歸檔（不中斷主排程）：{exc}")
        return 0

    try:
        res = archive_tdcc_snapshot(csv_text, out_dir=args.out_dir, force=args.force)
    except Exception as exc:
        print(f"⚠️ TDCC 資料解析失敗，略過本次歸檔（不中斷主排程）：{exc}")
        return 0

    status_label = "新增歸檔" if res["created_new"] else "已存在（保留不可變歷史檔）"
    print(
        f"✅ TDCC 大戶籌碼{status_label}：data_date={res['data_date']} "
        f"(PIT生效={res['pit_effective_date']})｜{res['stock_count']} 檔｜"
        f"累計歸檔 {res['archived_weeks_count']} 週"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
