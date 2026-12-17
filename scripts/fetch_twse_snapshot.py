#!/usr/bin/env python3
"""TWSE Pulse 每日盤前（08:00 TST）／盤後（18:00 TST）官方資料快照同步腳本。

直接於伺服器端（GitHub Actions）抓取 6 支 TWSE 官方端點（零瀏覽器 CORS 問題），
輸出：
- public/data/latest.json：供 TWSE Pulse 前端頁面啟動即秒開載入
- public/data/meta.json：供 Telegram 推播與前端排程徽章使用
- public/data/history/YYYY-MM-DD_<session>.json：每日快照歸檔
"""

from __future__ import annotations

import argparse
import json
import re
import ssl
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "public" / "data"
HISTORY_DIR = DATA_DIR / "history"

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
)

OPENAPI_URLS = {
    "STOCK_DAY_ALL": "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL",
    "BWIBBU_ALL": "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL",
    "STOCK_DAY_AVG_ALL": "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_AVG_ALL",
    "FMTQIK": "https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK",
    "MI_INDEX": "https://openapi.twse.com.tw/v1/exchangeReport/MI_INDEX",
}

TPEX_OPENAPI_URLS = {
    "TPEX_QUOTES": "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes",
    "TPEX_PERATIO": "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis",
}


def _http_get_json(url: str, timeout: int = 25) -> Any:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*"},
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _strip_html(s: Any) -> str:
    return re.sub(r"<[^>]*>", "", str(s or "")).strip()


def _parse_num(val: Any) -> float | None:
    if val is None:
        return None
    s = _strip_html(val).replace(",", "").replace("%", "").replace("+", "").strip()
    if not s or s in {"--", "-", "N/A", "null"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_date_ymd(raw: Any) -> str | None:
    s = str(raw or "").strip()
    if re.match(r"^\d{8}$", s):
        return s
    if re.match(r"^\d{7}$", s):
        return f"{int(s[:3]) + 1911:04d}{s[3:5]}{s[5:7]}"
    m = re.match(r"^(\d{2,4})[/-](\d{1,2})[/-](\d{1,2})$", s)
    if m:
        y = int(m.group(1))
        if y < 1911:
            y += 1911
        return f"{y:04d}{int(m.group(2)):02d}{int(m.group(3)):02d}"
    return None


def fetch_fmtqik_rwd(today_dt: datetime) -> tuple[list[dict[str, Any]], str | None]:
    for delta in (0, -10):
        ymd = (today_dt + timedelta(days=delta)).strftime("%Y%m%d")
        url = f"https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?response=json&date={ymd}"
        try:
            j = _http_get_json(url)
            if j.get("stat") == "OK" and j.get("fields") and j.get("data"):
                flds = [str(f).strip() for f in j["fields"]]
                i_date = next((i for i, f in enumerate(flds) if "日期" in f), 0)
                i_vol = next((i for i, f in enumerate(flds) if "成交股數" in f), 1)
                i_val = next((i for i, f in enumerate(flds) if "成交金額" in f), 2)
                i_tx = next((i for i, f in enumerate(flds) if "成交筆數" in f), 3)
                i_txi = next((i for i, f in enumerate(flds) if "加權股價指數" in f), 4)
                i_chg = next((i for i, f in enumerate(flds) if "漲跌點數" in f), 5)
                rows = [
                    {
                        "Date": r[i_date],
                        "TradeVolume": r[i_vol],
                        "TradeValue": r[i_val],
                        "Transaction": r[i_tx],
                        "TAIEX": r[i_txi],
                        "Change": r[i_chg],
                    }
                    for r in j["data"]
                ]
                latest_ymd = max((_parse_date_ymd(r["Date"]) or "" for r in rows), default="") or None
                return rows, latest_ymd
        except Exception:
            continue
    return [], None


def fetch_mi_index_rwd(start_ymd: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str | None]:
    cursor = datetime.strptime(start_ymd, "%Y%m%d")
    for _ in range(8):
        if cursor.weekday() >= 5:
            cursor -= timedelta(days=1)
            continue
        ymd = cursor.strftime("%Y%m%d")
        url = f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&date={ymd}&type=ALLBUT0999"
        try:
            j = _http_get_json(url, timeout=30)
            if j.get("stat") != "OK" or not j.get("tables"):
                cursor -= timedelta(days=1)
                continue
            date_str = j.get("date", ymd)
            stocks: list[dict[str, Any]] = []
            sectors: list[dict[str, Any]] = []

            for tbl in j["tables"]:
                flds = [str(f).strip() for f in (tbl.get("fields") or [])]
                data = tbl.get("data") or []
                if not flds or not data:
                    continue

                if any("證券代號" in f for f in flds) and any("收盤價" in f for f in flds):
                    i_code = next(i for i, f in enumerate(flds) if "證券代號" in f)
                    i_name = next(i for i, f in enumerate(flds) if "證券名稱" in f)
                    i_vol = next((i for i, f in enumerate(flds) if "成交股數" in f), -1)
                    i_tx = next((i for i, f in enumerate(flds) if "成交筆數" in f), -1)
                    i_val = next((i for i, f in enumerate(flds) if "成交金額" in f), -1)
                    i_open = next((i for i, f in enumerate(flds) if "開盤價" in f), -1)
                    i_high = next((i for i, f in enumerate(flds) if "最高價" in f), -1)
                    i_low = next((i for i, f in enumerate(flds) if "最低價" in f), -1)
                    i_close = next((i for i, f in enumerate(flds) if "收盤價" in f), -1)
                    i_dir = next((i for i, f in enumerate(flds) if "漲跌(+/-)" in f or f == "漲跌"), -1)
                    i_diff = next((i for i, f in enumerate(flds) if "漲跌價差" in f), -1)

                    for r in data:
                        d_txt = _strip_html(r[i_dir]) if i_dir >= 0 else ""
                        diff_txt = str(r[i_diff]).strip() if i_diff >= 0 else ""
                        if "X" in d_txt.upper():
                            chg_str = "X" + diff_txt
                        elif "-" in d_txt or "－" in d_txt:
                            chg_str = "-" + re.sub(r"^[+\-＋－]", "", diff_txt)
                        else:
                            chg_str = diff_txt
                        stocks.append(
                            {
                                "Date": date_str,
                                "Code": str(r[i_code]).strip(),
                                "Name": str(r[i_name]).strip(),
                                "TradeVolume": r[i_vol] if i_vol >= 0 else "",
                                "TradeValue": r[i_val] if i_val >= 0 else "",
                                "OpeningPrice": r[i_open] if i_open >= 0 else "",
                                "HighestPrice": r[i_high] if i_high >= 0 else "",
                                "LowestPrice": r[i_low] if i_low >= 0 else "",
                                "ClosingPrice": r[i_close] if i_close >= 0 else "",
                                "Change": chg_str,
                                "Transaction": r[i_tx] if i_tx >= 0 else "",
                            }
                        )

                if any(f == "指數" or "指數" in f for f in flds) and any("收盤指數" in f for f in flds):
                    i_idx = next(i for i, f in enumerate(flds) if f == "指數" or ("指數" in f and "收盤" not in f))
                    i_cls = next(i for i, f in enumerate(flds) if "收盤指數" in f)
                    i_dir = next((i for i, f in enumerate(flds) if "漲跌" in f and "點數" not in f and "百分比" not in f), -1)
                    i_pts = next((i for i, f in enumerate(flds) if "漲跌點數" in f), -1)
                    i_pct = next((i for i, f in enumerate(flds) if "漲跌百分比" in f), -1)
                    for r in data:
                        sectors.append(
                            {
                                "指數": _strip_html(r[i_idx]),
                                "收盤指數": r[i_cls],
                                "漲跌": _strip_html(r[i_dir]) if i_dir >= 0 else "",
                                "漲跌點數": r[i_pts] if i_pts >= 0 else "",
                                "漲跌百分比": r[i_pct] if i_pct >= 0 else "",
                            }
                        )

            if stocks or sectors:
                return stocks, sectors, date_str
        except Exception:
            pass
        cursor -= timedelta(days=1)
    return [], [], None


def fetch_bwibbu_rwd(target_ymd: str) -> list[dict[str, Any]]:
    url = f"https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?response=json&date={target_ymd}&selectType=ALL"
    try:
        j = _http_get_json(url)
        if j.get("stat") == "OK" and j.get("fields") and j.get("data"):
            flds = [str(f).strip() for f in j["fields"]]
            i_code = next(i for i, f in enumerate(flds) if "證券代號" in f)
            i_yield = next((i for i, f in enumerate(flds) if "殖利率" in f), -1)
            i_pe = next((i for i, f in enumerate(flds) if "本益比" in f), -1)
            i_pb = next((i for i, f in enumerate(flds) if "股價淨值比" in f), -1)
            return [
                {
                    "Code": str(r[i_code]).strip(),
                    "DividendYield": r[i_yield] if i_yield >= 0 else "",
                    "PEratio": r[i_pe] if i_pe >= 0 else "",
                    "PBratio": r[i_pb] if i_pb >= 0 else "",
                }
                for r in j["data"]
            ]
    except Exception:
        pass
    return []


def fetch_t86_smart(start_ymd: str) -> dict[str, Any] | None:
    cursor = datetime.strptime(start_ymd, "%Y%m%d")
    for _ in range(10):
        if cursor.weekday() >= 5:
            cursor -= timedelta(days=1)
            continue
        ymd = cursor.strftime("%Y%m%d")
        url = f"https://www.twse.com.tw/rwd/zh/fund/T86?response=json&date={ymd}&selectType=ALLBUT0999"
        try:
            j = _http_get_json(url)
            if j.get("stat") == "OK" and j.get("data"):
                return j
        except Exception:
            pass
        cursor -= timedelta(days=1)
    return None


def fetch_openapi_safe(key: str) -> list[dict[str, Any]]:
    try:
        data = _http_get_json(OPENAPI_URLS[key])
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


TPEX_PRESERVABLE_KEYS = ("TPEX_QUOTES", "TPEX_PERATIO")


def fetch_tpex_safe(
    key: str,
    timeout: int = 30,
    retries: int = 3,
    backoff_base: float = 2.0,
) -> list[dict[str, Any]]:
    """Best-effort TPEx (上櫃) OpenAPI fetcher with retry/backoff and warning logs."""
    url = TPEX_OPENAPI_URLS.get(key)
    if not url:
        return []
    attempts = max(1, int(retries))
    for attempt in range(1, attempts + 1):
        try:
            data = _http_get_json(url, timeout=timeout)
            if isinstance(data, list):
                return data
            print(
                f"[TWSE Pulse Sync] WARN: {key} attempt {attempt}/{attempts} returned non-list payload ({type(data).__name__})."
            )
            return []
        except Exception as exc:
            print(
                f"[TWSE Pulse Sync] WARN: {key} attempt {attempt}/{attempts} failed: {type(exc).__name__}: {exc}"
            )
            if attempt < attempts and backoff_base > 0:
                time.sleep(backoff_base * (2 ** (attempt - 1)))
    return []


def load_previous_snapshot(path: Path) -> dict[str, Any] | None:
    """Load an existing latest.json snapshot if present and valid JSON."""
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            return payload
    except Exception as exc:
        print(f"[TWSE Pulse Sync] WARN: failed to read previous snapshot {path}: {type(exc).__name__}: {exc}")
    return None


def preserve_tpex_from_previous(
    raw: dict[str, Any],
    previous_snapshot: dict[str, Any] | None,
) -> list[str]:
    """Carry forward non-empty TPEx lists from previous snapshot when live fetch returns empty."""
    preserved: list[str] = []
    prev_raw = previous_snapshot.get("raw") if isinstance(previous_snapshot, dict) else None
    if not isinstance(prev_raw, dict):
        return preserved
    for key in TPEX_PRESERVABLE_KEYS:
        current_val = raw.get(key)
        prev_val = prev_raw.get(key)
        if (not isinstance(current_val, list) or len(current_val) == 0) and isinstance(prev_val, list) and len(prev_val) > 0:
            raw[key] = prev_val
            preserved.append(key)
            print(
                f"[TWSE Pulse Sync] WARN: {key} live fetch returned 0 rows; preserved {len(prev_val)} rows from previous snapshot."
            )
    return preserved


def compute_pulse_meta(
    raw: dict[str, Any],
    session: str,
    updated_at: str,
    preserved_endpoints: list[str] | None = None,
) -> dict[str, Any]:
    fmtqik = raw.get("FMTQIK") or []
    latest_mkt = fmtqik[-1] if fmtqik else {}
    trade_val_bn = None
    tv = _parse_num(latest_mkt.get("TradeValue"))
    if tv is not None:
        trade_val_bn = round(tv / 1e8, 2)

    # T86 土洋合買摘要
    both_buy: list[dict[str, Any]] = []
    t86 = raw.get("T86")
    t86_date = (t86 or {}).get("date", "--")
    if isinstance(t86, dict) and t86.get("fields") and t86.get("data"):
        flds = [str(f).replace(" ", "") for f in t86["fields"]]
        i_code = next((i for i, f in enumerate(flds) if "證券代號" in f), 0)
        i_name = next((i for i, f in enumerate(flds) if "證券名稱" in f), 1)
        i_fex = next((i for i, f in enumerate(flds) if "外陸資買賣超股數" in f), -1)
        i_tr = next((i for i, f in enumerate(flds) if "投信買賣超股數" in f), -1)
        i_tot = next((i for i, f in enumerate(flds) if "三大法人買賣超股數" in f), -1)
        for r in t86["data"]:
            code = str(r[i_code]).strip()
            if not re.match(r"^[1-9]\d{3}$", code):
                continue
            f_lots = (_parse_num(r[i_fex]) or 0.0) / 1000.0 if i_fex >= 0 else 0.0
            t_lots = (_parse_num(r[i_tr]) or 0.0) / 1000.0 if i_tr >= 0 else 0.0
            tot_lots = (_parse_num(r[i_tot]) or 0.0) / 1000.0 if i_tot >= 0 else (f_lots + t_lots)
            if f_lots > 0 and t_lots > 0 and tot_lots >= 500:
                both_buy.append(
                    {
                        "code": code,
                        "name": str(r[i_name]).strip(),
                        "foreign_lots": round(f_lots),
                        "trust_lots": round(t_lots),
                        "total_lots": round(tot_lots),
                    }
                )
        both_buy.sort(key=lambda x: x["total_lots"], reverse=True)

    meta: dict[str, Any] = {
        "session": session,
        "session_label": "盤前 08:00" if session == "premarket" else "盤後 18:00",
        "updated_at_taipei": updated_at,
        "trade_date": latest_mkt.get("Date", "--"),
        "t86_date": t86_date,
        "taiex": latest_mkt.get("TAIEX", "--"),
        "taiex_change": latest_mkt.get("Change", "--"),
        "trade_value_billion_twd": trade_val_bn,
        "stock_count": len(raw.get("STOCK_DAY_ALL") or []),
        "endpoint_counts": {
            "STOCK_DAY_ALL": len(raw.get("STOCK_DAY_ALL") or []),
            "BWIBBU_ALL": len(raw.get("BWIBBU_ALL") or []),
            "STOCK_DAY_AVG_ALL": len(raw.get("STOCK_DAY_AVG_ALL") or []),
            "FMTQIK": len(fmtqik),
            "MI_INDEX": len(raw.get("MI_INDEX") or []),
            "T86": len((t86 or {}).get("data") or []),
            "TPEX_QUOTES": len(raw.get("TPEX_QUOTES") or []),
            "TPEX_PERATIO": len(raw.get("TPEX_PERATIO") or []),
        },
        "top_both_buy_5": both_buy[:5],
    }
    if preserved_endpoints:
        meta["preserved_endpoints"] = list(preserved_endpoints)
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description="抓取 TWSE 6 支官方端點快照供 TWSE Pulse 平台使用")
    parser.add_argument(
        "--session",
        choices=("premarket", "postmarket"),
        default="postmarket",
        help="排程時段標記（premarket=盤前08:00 / postmarket=盤後18:00）",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="產出空的結構驗證檔（不連線 TWSE，供離線驗證腳本流程）",
    )
    args = parser.parse_args()

    now_tp = datetime.now(TAIPEI_TZ)
    updated_at = now_tp.strftime("%Y-%m-%d %H:%M Asia/Taipei")
    today_ymd = now_tp.strftime("%Y%m%d")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)

    if args.sample:
        raw: dict[str, Any] = {
            "STOCK_DAY_ALL": [],
            "BWIBBU_ALL": [],
            "STOCK_DAY_AVG_ALL": [],
            "FMTQIK": [],
            "MI_INDEX": [],
            "T86": None,
            "TPEX_QUOTES": [],
            "TPEX_PERATIO": [],
        }
    else:
        print(f"[TWSE Pulse Sync] 開始抓取官方端點 ({args.session}, {updated_at})...")
        fmtqik, latest_ymd = fetch_fmtqik_rwd(now_tp)
        if not fmtqik:
            fmtqik = fetch_openapi_safe("FMTQIK")
        target_ymd = latest_ymd or today_ymd

        avg_all = fetch_openapi_safe("STOCK_DAY_AVG_ALL")
        stocks, sectors, mi_ymd = fetch_mi_index_rwd(target_ymd)
        if not stocks:
            stocks = fetch_openapi_safe("STOCK_DAY_ALL")
        if not sectors:
            sectors = fetch_openapi_safe("MI_INDEX")

        bwibbu = fetch_bwibbu_rwd(mi_ymd or target_ymd)
        if not bwibbu:
            bwibbu = fetch_openapi_safe("BWIBBU_ALL")

        t86 = fetch_t86_smart(mi_ymd or target_ymd)
        tpex_quotes = fetch_tpex_safe("TPEX_QUOTES")
        tpex_peratio = fetch_tpex_safe("TPEX_PERATIO")
        raw = {
            "STOCK_DAY_ALL": stocks,
            "BWIBBU_ALL": bwibbu,
            "STOCK_DAY_AVG_ALL": avg_all,
            "FMTQIK": fmtqik,
            "MI_INDEX": sectors,
            "T86": t86,
            "TPEX_QUOTES": tpex_quotes,
            "TPEX_PERATIO": tpex_peratio,
        }

    latest_path = DATA_DIR / "latest.json"
    meta_path = DATA_DIR / "meta.json"
    hist_path = HISTORY_DIR / f"{now_tp.strftime('%Y-%m-%d')}_{args.session}.json"

    preserved_endpoints: list[str] = []
    if not args.sample:
        previous_snapshot = load_previous_snapshot(latest_path)
        preserved_endpoints = preserve_tpex_from_previous(raw, previous_snapshot)

    meta = compute_pulse_meta(
        raw,
        args.session,
        updated_at,
        preserved_endpoints=preserved_endpoints,
    )
    snapshot = {"meta": meta, "raw": raw}

    latest_path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    hist_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print("✅ TWSE Pulse 快照寫入完成:", json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
