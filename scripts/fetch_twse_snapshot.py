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
from datetime import date, datetime, timedelta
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


COMMON_STOCK_RE = re.compile(r"^[1-9]\d{3}$")
CHIP_HISTORY_MAX_DAYS = 10


def is_common_stock(code: str) -> bool:
    """判斷是否為一般上市櫃普通股（4 碼 1000-9999，排除 00xx ETF 與 91xx TDR）。"""
    c = str(code or "").strip()
    return bool(COMMON_STOCK_RE.match(c)) and not c.startswith("91")


def _ymd_to_iso(raw_date: Any) -> str | None:
    ymd = _parse_date_ymd(raw_date)
    if not ymd or len(ymd) != 8:
        return None
    return f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"


def _has_t86_flow_columns(t86_json: dict[str, Any] | None) -> bool:
    if not isinstance(t86_json, dict) or not t86_json.get("fields"):
        return False
    flds = [str(f).replace(" ", "") for f in t86_json["fields"]]
    return any(
        ("外陸資買賣超股數" in f) or ("投信買賣超股數" in f) or ("三大法人買賣超股數" in f)
        for f in flds
    )


def parse_t86_day(t86_json: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """解析單日 TWSE T86 JSON，計算主動主力買賣超（外資+投信+自營自行，排除自營避險）。"""
    if not isinstance(t86_json, dict) or not t86_json.get("fields") or not t86_json.get("data"):
        return {}

    flds = [str(f).replace(" ", "") for f in t86_json["fields"]]
    i_code = next((i for i, f in enumerate(flds) if "證券代號" in f), 0)
    i_name = next((i for i, f in enumerate(flds) if "證券名稱" in f), 1)
    i_fex = next(
        (i for i, f in enumerate(flds) if "外陸資買賣超股數" in f and "外資自營商" not in f),
        -1,
    )
    if i_fex < 0:
        i_fex = next((i for i, f in enumerate(flds) if "外陸資買賣超股數" in f), -1)
    i_fself = next((i for i, f in enumerate(flds) if "外資自營商買賣超股數" in f), -1)
    i_tr = next((i for i, f in enumerate(flds) if "投信買賣超股數" in f), -1)
    i_dself = next(
        (i for i, f in enumerate(flds) if "自營商買賣超股數" in f and "自行買賣" in f),
        -1,
    )
    i_dhedge = next(
        (i for i, f in enumerate(flds) if "自營商買賣超股數" in f and "避險" in f),
        -1,
    )
    i_tot = next((i for i, f in enumerate(flds) if "三大法人買賣超股數" in f), -1)

    parsed: dict[str, dict[str, Any]] = {}
    for r in t86_json["data"]:
        if not isinstance(r, (list, tuple)) or len(r) <= i_code:
            continue
        code = str(r[i_code]).strip()
        if not code:
            continue
        name = str(r[i_name]).strip() if i_name >= 0 and len(r) > i_name else ""

        f_ex_sh = (_parse_num(r[i_fex]) or 0.0) if i_fex >= 0 and len(r) > i_fex else 0.0
        f_self_sh = (_parse_num(r[i_fself]) or 0.0) if i_fself >= 0 and len(r) > i_fself else 0.0
        tr_sh = (_parse_num(r[i_tr]) or 0.0) if i_tr >= 0 and len(r) > i_tr else 0.0
        ds_sh = (_parse_num(r[i_dself]) or 0.0) if i_dself >= 0 and len(r) > i_dself else 0.0
        dh_sh = (_parse_num(r[i_dhedge]) or 0.0) if i_dhedge >= 0 and len(r) > i_dhedge else 0.0

        f_lots = int(round((f_ex_sh + f_self_sh) / 1000.0))
        t_lots = int(round(tr_sh / 1000.0))
        ds_lots = int(round(ds_sh / 1000.0))
        dh_lots = int(round(dh_sh / 1000.0))
        # 主動主力買賣超：明確排除被動權證避險部位 (dh_lots)
        mf_lots = f_lots + t_lots + ds_lots

        if i_tot >= 0 and len(r) > i_tot:
            inst_lots = int(round((_parse_num(r[i_tot]) or 0.0) / 1000.0))
        else:
            inst_lots = mf_lots + dh_lots

        parsed[code] = {
            "name": name,
            "mf_lots": mf_lots,
            "inst_lots": inst_lots,
            "f_lots": f_lots,
            "t_lots": t_lots,
            "ds_lots": ds_lots,
            "dh_lots": dh_lots,
        }
    return parsed


def parse_mi_margn_day(margn_json: dict[str, Any] | None) -> dict[str, int]:
    """解析 TWSE RWD MI_MARGN JSON，回傳 {code: 融資單日增減張數}。"""
    if not isinstance(margn_json, dict):
        return {}

    tables: list[dict[str, Any]] = []
    if isinstance(margn_json.get("tables"), list):
        tables = [t for t in margn_json["tables"] if isinstance(t, dict)]
    elif margn_json.get("fields") and margn_json.get("data"):
        tables = [margn_json]

    for tbl in tables:
        flds = [str(f).replace(" ", "") for f in (tbl.get("fields") or [])]
        data = tbl.get("data") or []
        if not flds or not data:
            continue
        i_code = next(
            (i for i, f in enumerate(flds) if "股票代號" in f or "證券代號" in f),
            -1,
        )
        # 融資「前日餘額」與「今日餘額」位於表格前半部（融券位於後半部），取首次出現索引
        i_prev = next((i for i, f in enumerate(flds) if "前日餘額" in f), -1)
        i_curr = next((i for i, f in enumerate(flds) if "今日餘額" in f), -1)
        if i_code < 0 or i_prev < 0 or i_curr < 0:
            continue

        result: dict[str, int] = {}
        for r in data:
            if not isinstance(r, (list, tuple)) or len(r) <= max(i_code, i_prev, i_curr):
                continue
            code = str(r[i_code]).strip()
            if not code:
                continue
            prev_bal = _parse_num(r[i_prev])
            curr_bal = _parse_num(r[i_curr])
            if prev_bal is None or curr_bal is None:
                continue
            result[code] = int(round(curr_bal - prev_bal))
        if result:
            return result
    return {}


def build_day_chip_record(
    t86_parsed: dict[str, dict[str, Any]],
    margn_parsed: dict[str, int] | None = None,
    stocks_list: list[dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """合併單日 T86、融資增減與行情量價為緊湊型每檔籌碼紀錄。"""
    margn_map = margn_parsed or {}
    quote_map: dict[str, tuple[int, float]] = {}
    for row in stocks_list or []:
        if not isinstance(row, dict):
            continue
        code = str(row.get("Code") or "").strip()
        if not code:
            continue
        vol_sh = _parse_num(row.get("TradeVolume")) or 0.0
        close_px = _parse_num(row.get("ClosingPrice")) or 0.0
        quote_map[code] = (int(round(vol_sh / 1000.0)), round(float(close_px), 2))

    all_codes = sorted(set(t86_parsed.keys()) | set(margn_map.keys()))
    day_rec: dict[str, dict[str, Any]] = {}
    for code in all_codes:
        t = t86_parsed.get(code)
        vol_lots, close_px = quote_map.get(code, (0, 0.0))
        day_rec[code] = {
            "mf_lots": int(t["mf_lots"]) if t else 0,
            "inst_lots": int(t["inst_lots"]) if t else 0,
            "f_lots": int(t["f_lots"]) if t else 0,
            "t_lots": int(t["t_lots"]) if t else 0,
            "ds_lots": int(t["ds_lots"]) if t else 0,
            "dh_lots": int(t["dh_lots"]) if t else 0,
            "mg_diff": int(margn_map.get(code, 0)),
            "vol_lots": vol_lots,
            "close": close_px,
        }
    return day_rec


def compute_chip_accumulation_summary(
    days_map: dict[str, dict[str, dict[str, Any]]],
    *,
    window_days: int = CHIP_HISTORY_MAX_DAYS,
) -> dict[str, Any]:
    """依據最近 window_days 個交易日籌碼紀錄計算 5D/10D 主力累積買進摘要。"""
    sorted_dates = sorted(days_map.keys())[-max(1, int(window_days)) :]
    if not sorted_dates:
        return {"window_days": 0, "as_of_date": "", "by_code": {}}

    dates_5d = sorted_dates[-5:]
    all_codes: set[str] = set()
    for d in sorted_dates:
        all_codes.update((days_map.get(d) or {}).keys())

    by_code: dict[str, dict[str, Any]] = {}
    for code in sorted(all_codes):
        mf_5d = 0
        mf_10d = 0
        vol_5d = 0
        mf_buy_days_5d = 0
        mg_5d = 0
        f_5d = 0
        t_5d = 0
        days_count = 0

        for d in sorted_dates:
            rec = (days_map.get(d) or {}).get(code)
            if rec is None:
                continue
            days_count += 1
            mf_10d += int(rec.get("mf_lots", 0))

        for d in dates_5d:
            rec = (days_map.get(d) or {}).get(code)
            if rec is None:
                continue
            mf_val = int(rec.get("mf_lots", 0))
            mf_5d += mf_val
            vol_5d += int(rec.get("vol_lots", 0))
            if mf_val > 0:
                mf_buy_days_5d += 1
            mg_5d += int(rec.get("mg_diff", 0))
            f_5d += int(rec.get("f_lots", 0))
            t_5d += int(rec.get("t_lots", 0))

        mf_streak = 0
        for d in reversed(sorted_dates):
            rec = (days_map.get(d) or {}).get(code)
            if rec is None or int(rec.get("mf_lots", 0)) <= 0:
                break
            mf_streak += 1

        conc_pct = round((mf_5d / vol_5d) * 100.0, 2) if vol_5d > 0 else 0.0
        by_code[code] = {
            "mf_5d_lots": mf_5d,
            "mf_10d_lots": mf_10d,
            "mf_5d_conc_pct": conc_pct,
            "mf_buy_days_5d": mf_buy_days_5d,
            "mf_streak_days": mf_streak,
            "mg_5d_diff_lots": mg_5d,
            "f_5d_lots": f_5d,
            "t_5d_lots": t_5d,
            "days_count": days_count,
        }

    return {
        "window_days": len(sorted_dates),
        "as_of_date": sorted_dates[-1],
        "by_code": by_code,
    }


def load_chip_history(path: Path) -> dict[str, Any]:
    """載入既有的 public/data/chip_history.json（若不存在或損毀則回傳空結構）。"""
    if not path.exists():
        return {"updated_at": "", "dates": [], "days": {}, "summary": {"window_days": 0, "as_of_date": "", "by_code": {}}}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(obj, dict) and isinstance(obj.get("days"), dict):
            return obj
    except Exception as exc:
        print(f"[TWSE Pulse Sync] WARN: failed to read chip history {path}: {type(exc).__name__}: {exc}")
    return {"updated_at": "", "dates": [], "days": {}, "summary": {"window_days": 0, "as_of_date": "", "by_code": {}}}


def update_chip_history(
    history_path: Path,
    new_days: dict[str, dict[str, dict[str, Any]]],
    *,
    updated_at: str,
    max_days: int = CHIP_HISTORY_MAX_DAYS,
) -> dict[str, Any]:
    """合併新交易日籌碼紀錄、維持最近 max_days 個交易日並寫入 chip_history.json。"""
    existing = load_chip_history(history_path)
    merged_days: dict[str, dict[str, dict[str, Any]]] = dict(existing.get("days") or {})
    for iso_date, day_data in new_days.items():
        if iso_date and isinstance(day_data, dict) and day_data:
            merged_days[iso_date] = day_data

    keep_dates = sorted(merged_days.keys())[-max(1, int(max_days)) :]
    trimmed_days = {d: merged_days[d] for d in keep_dates}
    summary = compute_chip_accumulation_summary(trimmed_days, window_days=max_days)

    payload = {
        "updated_at": updated_at,
        "dates": keep_dates,
        "days": trimmed_days,
        "summary": summary,
    }
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return payload


def fetch_t86_for_date(ymd: str, timeout: int = 15) -> dict[str, Any] | None:
    url = f"https://www.twse.com.tw/rwd/zh/fund/T86?response=json&date={ymd}&selectType=ALLBUT0999"
    try:
        j = _http_get_json(url, timeout=timeout)
        if isinstance(j, dict) and j.get("stat") == "OK" and j.get("data"):
            return j
    except Exception:
        pass
    return None


def fetch_mi_margn_for_date(ymd: str, timeout: int = 15) -> dict[str, Any] | None:
    url = f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?response=json&date={ymd}&selectType=ALL"
    try:
        j = _http_get_json(url, timeout=timeout)
        if isinstance(j, dict) and j.get("stat") == "OK":
            return j
    except Exception:
        pass
    return None


def fetch_mi_index_stocks_for_date(ymd: str, timeout: int = 15) -> list[dict[str, Any]]:
    url = f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&date={ymd}&type=ALLBUT0999"
    try:
        j = _http_get_json(url, timeout=timeout)
        if not isinstance(j, dict) or j.get("stat") != "OK" or not j.get("tables"):
            return []
        for tbl in j["tables"]:
            flds = [str(f).strip() for f in (tbl.get("fields") or [])]
            data = tbl.get("data") or []
            if any("證券代號" in f for f in flds) and any("收盤價" in f for f in flds):
                i_code = next(i for i, f in enumerate(flds) if "證券代號" in f)
                i_vol = next((i for i, f in enumerate(flds) if "成交股數" in f), -1)
                i_close = next((i for i, f in enumerate(flds) if "收盤價" in f), -1)
                return [
                    {
                        "Code": str(r[i_code]).strip(),
                        "TradeVolume": r[i_vol] if i_vol >= 0 else "",
                        "ClosingPrice": r[i_close] if i_close >= 0 else "",
                    }
                    for r in data
                    if isinstance(r, (list, tuple)) and len(r) > i_code
                ]
    except Exception:
        pass
    return []


def sync_chip_history(
    raw: dict[str, Any],
    data_dir: Path,
    updated_at: str,
    *,
    max_days: int = CHIP_HISTORY_MAX_DAYS,
    backfill_sleep: float = 0.35,
    enable_network_backfill: bool = True,
) -> dict[str, Any]:
    """同步當日與缺少之歷史交易日主力/融資資料，回傳 CHIP_ACCUM 摘要。"""
    history_path = data_dir / "chip_history.json"
    existing = load_chip_history(history_path)
    existing_days: dict[str, Any] = existing.get("days") or {}

    t86 = raw.get("T86")
    t86_ymd = _parse_date_ymd((t86 or {}).get("date")) if isinstance(t86, dict) else None
    t86_iso = _ymd_to_iso(t86_ymd)
    has_flow_cols = _has_t86_flow_columns(t86)

    new_days: dict[str, dict[str, dict[str, Any]]] = {}
    if t86_iso and has_flow_cols:
        t86_parsed = parse_t86_day(t86)
        margn_parsed: dict[str, int] = {}
        if enable_network_backfill and t86_ymd:
            margn_json = fetch_mi_margn_for_date(t86_ymd)
            margn_parsed = parse_mi_margn_day(margn_json)
        day_rec = build_day_chip_record(t86_parsed, margn_parsed, raw.get("STOCK_DAY_ALL"))
        if day_rec:
            new_days[t86_iso] = day_rec

        # 若快取不足 max_days 個交易日，禮貌性回補缺漏日期（已快取日期直接重用）
        known_dates = set(existing_days.keys()) | set(new_days.keys())
        if enable_network_backfill and t86_ymd and len(known_dates) < max_days:
            cursor = datetime.strptime(t86_ymd, "%Y%m%d") - timedelta(days=1)
            consecutive_failures = 0
            for _ in range(20):
                if len(known_dates) >= max_days or consecutive_failures >= 3:
                    break
                if cursor.weekday() >= 5:
                    cursor -= timedelta(days=1)
                    continue
                ymd = cursor.strftime("%Y%m%d")
                iso = cursor.strftime("%Y-%m-%d")
                cursor -= timedelta(days=1)
                if iso in known_dates:
                    continue
                if backfill_sleep > 0:
                    time.sleep(backfill_sleep)
                hist_t86 = fetch_t86_for_date(ymd)
                if not hist_t86:
                    consecutive_failures += 1
                    continue
                consecutive_failures = 0
                if backfill_sleep > 0:
                    time.sleep(backfill_sleep)
                hist_margn = fetch_mi_margn_for_date(ymd)
                if backfill_sleep > 0:
                    time.sleep(backfill_sleep)
                hist_stocks = fetch_mi_index_stocks_for_date(ymd)
                rec = build_day_chip_record(
                    parse_t86_day(hist_t86),
                    parse_mi_margn_day(hist_margn),
                    hist_stocks,
                )
                if rec:
                    new_days[iso] = rec
                    known_dates.add(iso)

    if new_days:
        updated = update_chip_history(history_path, new_days, updated_at=updated_at, max_days=max_days)
        return updated["summary"]

    if existing_days:
        return compute_chip_accumulation_summary(existing_days, window_days=max_days)
    return {"window_days": 0, "as_of_date": "", "by_code": {}}


def compute_top_smart_money_5(
    chip_summary: dict[str, Any] | None,
    tdcc_latest: dict[str, Any] | None = None,
    name_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """篩選主力5日累買 > 0 且非異常 TDCC 大戶累積增加 > 0 之 Top 5（無 TDCC 時退回主力5日累買 Top 5）。"""
    by_code = (chip_summary or {}).get("by_code") if isinstance(chip_summary, dict) else None
    if not isinstance(by_code, dict) or not by_code:
        return []

    names = name_map or {}
    tdcc_by_code = (tdcc_latest or {}).get("by_code") if isinstance(tdcc_latest, dict) else None
    has_tdcc = isinstance(tdcc_by_code, dict) and len(tdcc_by_code) > 0

    resonant: list[dict[str, Any]] = []
    fallback: list[dict[str, Any]] = []

    for code, c in by_code.items():
        if not is_common_stock(code):
            continue
        mf_5d = int(c.get("mf_5d_lots", 0))
        if mf_5d <= 0:
            continue
        item_base = {
            "code": code,
            "name": names.get(code, ""),
            "mf_5d_lots": mf_5d,
            "mf_streak_days": int(c.get("mf_streak_days", 0)),
            "mf_5d_conc_pct": float(c.get("mf_5d_conc_pct", 0.0)),
            "w400_cum_pp": None,
            "w400_cum_lots": None,
        }
        fallback.append(item_base)

        if has_tdcc:
            t = tdcc_by_code.get(code)
            if isinstance(t, dict) and not t.get("is_anomaly") and float(t.get("w400_cum_pp", 0.0)) > 0:
                resonant.append(
                    {
                        **item_base,
                        "w400_cum_pp": round(float(t.get("w400_cum_pp", 0.0)), 2),
                        "w400_cum_lots": int(t.get("w400_cum_lots", 0)),
                    }
                )

    if has_tdcc and resonant:
        resonant.sort(key=lambda x: (x["mf_5d_lots"], x["w400_cum_pp"] or 0.0), reverse=True)
        return resonant[:5]

    fallback.sort(key=lambda x: x["mf_5d_lots"], reverse=True)
    return fallback[:5]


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


def _build_stock_name_map(raw: dict[str, Any]) -> dict[str, str]:
    name_map: dict[str, str] = {}
    for row in raw.get("STOCK_DAY_ALL") or []:
        if isinstance(row, dict):
            code = str(row.get("Code") or "").strip()
            name = str(row.get("Name") or "").strip()
            if code and name:
                name_map[code] = name
    t86 = raw.get("T86")
    if isinstance(t86, dict) and t86.get("fields") and t86.get("data"):
        flds = [str(f).replace(" ", "") for f in t86["fields"]]
        i_code = next((i for i, f in enumerate(flds) if "證券代號" in f), 0)
        i_name = next((i for i, f in enumerate(flds) if "證券名稱" in f), 1)
        for r in t86["data"]:
            if isinstance(r, (list, tuple)) and len(r) > max(i_code, i_name):
                code = str(r[i_code]).strip()
                name = str(r[i_name]).strip()
                if code and name and code not in name_map:
                    name_map[code] = name
    return name_map


def _load_tdcc_latest(data_dir: Path) -> dict[str, Any] | None:
    tdcc_path = data_dir / "tdcc" / "latest.json"
    if not tdcc_path.exists():
        return None
    try:
        obj = json.loads(tdcc_path.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    return None


def compute_pulse_meta(
    raw: dict[str, Any],
    session: str,
    updated_at: str,
    preserved_endpoints: list[str] | None = None,
    tdcc_latest: dict[str, Any] | None = None,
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

    name_map = _build_stock_name_map(raw)
    top_smart_money_5 = compute_top_smart_money_5(
        raw.get("CHIP_ACCUM"),
        tdcc_latest=tdcc_latest,
        name_map=name_map,
    )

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
        "top_smart_money_5": top_smart_money_5,
    }
    if preserved_endpoints:
        meta["preserved_endpoints"] = list(preserved_endpoints)
    return meta


def parse_roc_date_to_iso(raw: str | None) -> str | None:
    """Parse ROC date like '115/12/30' or ISO '2026-12-30' / '20261230' into 'YYYY-MM-DD'."""
    text = str(raw or "").strip()
    m_roc = re.match(r"^(\d{2,3})[/\-](\d{1,2})[/\-](\d{1,2})$", text)
    if m_roc:
        try:
            return date(
                int(m_roc.group(1)) + 1911,
                int(m_roc.group(2)),
                int(m_roc.group(3)),
            ).isoformat()
        except ValueError:
            return None
    m_iso = re.match(r"^(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})$", text)
    if m_iso:
        try:
            return date(
                int(m_iso.group(1)),
                int(m_iso.group(2)),
                int(m_iso.group(3)),
            ).isoformat()
        except ValueError:
            return None
    m_ymd = re.match(r"^(\d{4})(\d{2})(\d{2})$", text)
    if m_ymd:
        try:
            return date(
                int(m_ymd.group(1)),
                int(m_ymd.group(2)),
                int(m_ymd.group(3)),
            ).isoformat()
        except ValueError:
            return None
    return None


def resolve_history_archive_date(
    session: str,
    now_tp: datetime,
    meta: dict[str, Any],
) -> str:
    """Resolve ISO date for public/data/history/YYYY-MM-DD_<session>.json.

    When a postmarket run is delayed past midnight Asia/Taipei (hour < 14),
    derive the archive date from meta['trade_date'] (falling back to t86_date
    or yesterday) so history files are never stamped with the next calendar day.
    """
    if session == "postmarket" and now_tp.hour < 14:
        trade_iso = parse_roc_date_to_iso(meta.get("trade_date"))
        if trade_iso:
            return trade_iso
        t86_iso = parse_roc_date_to_iso(meta.get("t86_date"))
        if t86_iso:
            return t86_iso
        return (now_tp - timedelta(days=1)).strftime("%Y-%m-%d")
    return now_tp.strftime("%Y-%m-%d")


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
    updated_at_iso = now_tp.isoformat(timespec="seconds")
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
            "CHIP_ACCUM": {"window_days": 0, "as_of_date": "", "by_code": {}},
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
        raw["CHIP_ACCUM"] = sync_chip_history(raw, DATA_DIR, updated_at_iso)

    latest_path = DATA_DIR / "latest.json"
    meta_path = DATA_DIR / "meta.json"

    preserved_endpoints: list[str] = []
    if not args.sample:
        previous_snapshot = load_previous_snapshot(latest_path)
        preserved_endpoints = preserve_tpex_from_previous(raw, previous_snapshot)

    tdcc_latest = None if args.sample else _load_tdcc_latest(DATA_DIR)
    meta = compute_pulse_meta(
        raw,
        args.session,
        updated_at,
        preserved_endpoints=preserved_endpoints,
        tdcc_latest=tdcc_latest,
    )
    archive_date = resolve_history_archive_date(args.session, now_tp, meta)
    hist_path = HISTORY_DIR / f"{archive_date}_{args.session}.json"
    snapshot = {"meta": meta, "raw": raw}

    latest_path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    hist_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print("✅ TWSE Pulse 快照寫入完成:", json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
