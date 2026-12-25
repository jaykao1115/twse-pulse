#!/usr/bin/env python3
"""建立 TWSE Pulse 模擬帳本與盤前／盤後選股稽核資料檔（public/data/paper_ledger.json）。

功能：
1. 讀取 `twse-premarket-brief`（盤前觀察股清單）與 `twse-postmarket-brief`（盤後官方收盤、
   確定性 OHLC 稽核 `audit_metrics_YYYY-MM-DD.json` 與次日候選 `postmarket_candidates_YYYY-MM-DD.json`）。
   支援直接從本地目錄（--premarket-dir / --postmarket-dir）或公開 GitHub Repo API/Raw 同步。
2. 結合 `public/data/latest.json`（TWSE 官方收盤快照）進行即時市值結算（Mark-to-Market）。
3. 採 NT$ 100,000 起始資金與真實台股交易成本（0.28 折手續費＋0.30% 波段／0.15% 當沖證交稅），
   計算模擬帳本淨值曲線 vs 加權指數基準、每日選股稽核勝率、目前模擬持股與最新量化候選名單。
4. 嚴守誠實揭露原則：明示波段策略為「研究追蹤／模擬單觀察（Paper-Trade / Research Only）」，
   當沖名單為「僅供高流動性觀察（Watchlist-Only），嚴禁自動化實盤當沖」。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

TAIPEI_TZ = timezone(timedelta(hours=8))

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "public" / "data"
LATEST_SNAPSHOT_PATH = DATA_DIR / "latest.json"
OUT_LEDGER_PATH = DATA_DIR / "paper_ledger.json"

DEFAULT_PREMARKET_REPO = "jaykao1115/twse-premarket-brief"
DEFAULT_POSTMARKET_REPO = "jaykao1115/twse-postmarket-brief"

INITIAL_CAPITAL_TWD = 100_000.0
HOLDING_HORIZON_DAYS = 20
SWING_ROUND_TRIP_COST = 0.001425 * 2 * 0.28 + 0.0030  # 0.3798%
DAYTRADE_ROUND_TRIP_COST = 0.001425 * 2 * 0.28 + 0.0015  # 0.2298%

DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# 來自 703 交易日無倖存者偏差面板單次觸碰鎖定樣本外（2026-02-10..2026-11-27, 191d）之實證基準
OOS_REFERENCE = {
    "panel_span": "2024-01-02 ~ 2026-11-27（703 交易日，1,111 檔）",
    "oos_span": "2026-02-10 ~ 2026-11-27（191 交易日，單次觸碰鎖定樣本外）",
    "primary_swing": {
        "strategy_id": "sw_sector_flow_20d_k5",
        "label": "類股籌碼輪動波段 (20d Top-5)",
        "gross_cagr_pct": 11.09,
        "net_cagr_pct": 0.48,
        "net_sharpe": 0.122,
        "mdd_pct": -20.33,
        "perm_p": 0.003,
        "fdr_q": 0.666,
        "dsr": 0.0218,
    },
    "regime_swing": {
        "strategy_id": "sw_rg_comp_lowvol_20d_k5",
        "label": "體制濾網低波動波段 (20d Top-5)",
        "net_cagr_pct": 0.04,
        "net_sharpe": 0.075,
        "mdd_pct": -11.98,
    },
    "daytrade": {
        "strategy_id": "dt_selective_regime_k3",
        "label": "精選體制當沖 (僅供觀察)",
        "net_cagr_pct": -81.17,
        "net_sharpe": -6.739,
        "mdd_pct": -72.07,
    },
    "old_baseline": {
        "swing_net_cagr_pct": -63.29,
        "daytrade_net_cagr_pct": -96.50,
    },
    "benchmarks": {
        "taiex_tr_cagr_pct": 31.72,
        "etf_0050_tr_cagr_pct": 35.24,
        "eligible_eqw_cagr_pct": -1.37,
    },
    "deployment_policy": "Paper-Trade / Research Only（模擬追蹤與研究專用，不建議直接實盤投入；長期配置以 0050 或大盤含息為基準）",
}


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if val == val else None
    s = str(val).strip().replace(",", "").replace("%", "").replace("+", "")
    if not s or s in {"-", "--", "---", "N/A", "NaN", "X", "除息", "除權"}:
        return None
    try:
        v = float(s)
        return v if v == v else None
    except ValueError:
        return None


def _http_get_json(url: str, timeout: int = 25) -> Any | None:
    headers = {
        "User-Agent": "TWSE-Pulse-Paper-Ledger/1.0",
        "Accept": "application/vnd.github+json, application/json",
    }
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or ""
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers, method="GET")
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None


def _list_repo_report_dates(repo: str, local_dir: Path | None) -> list[str]:
    if local_dir and local_dir.exists():
        dates = [
            p.name
            for p in local_dir.iterdir()
            if p.is_dir() and DATE_DIR_RE.match(p.name)
        ]
        return sorted(dates)

    api_url = f"https://api.github.com/repos/{repo}/contents/reports"
    items = _http_get_json(api_url)
    if not isinstance(items, list):
        return []
    dates = [
        str(it.get("name", ""))
        for it in items
        if isinstance(it, dict)
        and it.get("type") == "dir"
        and DATE_DIR_RE.match(str(it.get("name", "")))
    ]
    return sorted(dates)


def _load_report_json(
    repo: str, local_dir: Path | None, date_str: str, filename: str
) -> dict[str, Any] | None:
    if local_dir and local_dir.exists():
        fp = local_dir / date_str / filename
        if fp.exists():
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else None
            except Exception:
                return None
        return None

    raw_url = f"https://raw.githubusercontent.com/{repo}/main/reports/{date_str}/{filename}"
    data = _http_get_json(raw_url)
    return data if isinstance(data, dict) else None


def load_latest_twse_prices(snapshot_path: Path) -> tuple[dict[str, dict[str, Any]], str]:
    """從 public/data/latest.json 讀取最新官方收盤價與股票名稱。"""
    prices: dict[str, dict[str, Any]] = {}
    trade_date = ""
    if not snapshot_path.exists():
        return prices, trade_date
    try:
        snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except Exception:
        return prices, trade_date

    meta = snap.get("meta") or {}
    trade_date = str(meta.get("t86_date") or meta.get("trade_date") or "")
    raw = snap.get("raw") or {}
    for row in raw.get("STOCK_DAY_ALL") or []:
        if not isinstance(row, dict):
            continue
        code = str(row.get("Code") or "").strip()
        if not code:
            continue
        close_v = _safe_float(row.get("ClosingPrice"))
        open_v = _safe_float(row.get("OpeningPrice"))
        high_v = _safe_float(row.get("HighestPrice"))
        low_v = _safe_float(row.get("LowestPrice"))
        chg_v = _safe_float(row.get("Change"))
        prices[code] = {
            "code": code,
            "name": str(row.get("Name") or "").strip(),
            "open": open_v,
            "high": high_v,
            "low": low_v,
            "close": close_v,
            "change": chg_v,
        }
    return prices, trade_date


def _extract_codes(raw_bucket: Any) -> list[str]:
    out: list[str] = []
    if isinstance(raw_bucket, dict):
        # 兼容 nested dict 結構（例如 {"candidates": [...]}）
        for key in ("candidates", "items", "codes", "stocks"):
            if isinstance(raw_bucket.get(key), list):
                raw_bucket = raw_bucket[key]
                break
    if not isinstance(raw_bucket, list):
        return out
    seen: set[str] = set()
    for item in raw_bucket:
        code = ""
        if isinstance(item, dict):
            code = str(item.get("code") or "").strip()
        else:
            code = str(item).strip()
        if re.match(r"^\d{4}$", code) and code not in seen:
            seen.add(code)
            out.append(code)
    return out


def _extract_close_ohlc_map(close_facts: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """從 twse_close_facts_YYYY-MM-DD.json 萃取官方個股 OHLC 查表。"""
    ohlc_map: dict[str, dict[str, Any]] = {}
    if not isinstance(close_facts, dict):
        return ohlc_map

    def _ingest_entry(code: str, obj: dict[str, Any]) -> None:
        code = str(code).strip()
        if not re.match(r"^\d{4}$", code):
            return
        o = _safe_float(obj.get("open"))
        h = _safe_float(obj.get("high"))
        l = _safe_float(obj.get("low"))
        c = _safe_float(obj.get("close"))
        prev_c = _safe_float(obj.get("prev_close"))
        chg_pct = _safe_float(obj.get("change_pct"))
        if prev_c is None and c is not None and chg_pct is not None and (1 + chg_pct / 100.0) > 0:
            prev_c = round(c / (1 + chg_pct / 100.0), 4)
        ohlc_map[code] = {
            "code": code,
            "name": str(obj.get("name") or "").strip(),
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "prev_close": prev_c,
            "change_pct": chg_pct,
        }

    def _ingest_container(container: Any) -> None:
        if isinstance(container, dict):
            if isinstance(container.get("stocks"), (dict, list)):
                _ingest_container(container.get("stocks"))
            for k, v in container.items():
                if isinstance(v, dict) and re.match(r"^\d{4}$", str(k).strip()):
                    if str(k).strip() not in ohlc_map:
                        _ingest_entry(str(k), v)
        elif isinstance(container, list):
            for v in container:
                if isinstance(v, dict) and v.get("code"):
                    code_s = str(v["code"]).strip()
                    if code_s not in ohlc_map:
                        _ingest_entry(code_s, v)

    # 1. 頂層與 twse_mi_index 內的 watchlist_official_ohlc
    _ingest_container(close_facts.get("watchlist_official_ohlc"))

    # 2. twse_mi_index 內的各類個股 OHLC 結構
    mi = close_facts.get("twse_mi_index") or {}
    if isinstance(mi, dict):
        for key in ("watchlist_official_ohlc", "stocks_ohlc", "all_stocks", "stocks"):
            _ingest_container(mi.get(key))

    return ohlc_map


def _extract_taiex_info(close_facts: dict[str, Any] | None) -> tuple[float | None, float | None]:
    if not isinstance(close_facts, dict):
        return None, None
    fmtqik = close_facts.get("twse_fmtqik") or {}
    latest = fmtqik.get("latest") if isinstance(fmtqik, dict) else None
    if not isinstance(latest, dict):
        return None, None
    close_v = _safe_float(latest.get("taiex_close"))
    chg_v = _safe_float(latest.get("taiex_change"))
    return close_v, chg_v


def _normalize_audit_items(
    date_str: str,
    mode: str,
    codes: list[str],
    audit_metrics: dict[str, Any] | None,
    close_ohlc: dict[str, dict[str, Any]],
    latest_prices: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """優先使用確定性 audit_metrics JSON；若為早期歸檔日期則以官方 OHLC 即時客觀計算。"""
    rt_cost = DAYTRADE_ROUND_TRIP_COST if mode == "daytrade" else SWING_ROUND_TRIP_COST
    items_out: list[dict[str, Any]] = []

    # 1. 若已有確定性 audit_metrics，直接採用
    if isinstance(audit_metrics, dict):
        bucket = audit_metrics.get(mode)
        raw_items = None
        if isinstance(bucket, dict):
            raw_items = bucket.get("items") or bucket.get("audited")
        elif isinstance(bucket, list):
            raw_items = bucket
        if isinstance(raw_items, list) and raw_items:
            for it in raw_items:
                if not isinstance(it, dict):
                    continue
                code = str(it.get("code") or "").strip()
                if not code:
                    continue
                o_val = _safe_float(it.get("open"))
                c_val = _safe_float(it.get("close"))
                o2c = _safe_float(it.get("open_to_close_ret"))
                c2c = _safe_float(it.get("close_to_close_ret"))
                net_r = _safe_float(it.get("net_ret_est"))
                if net_r is None and o2c is not None:
                    net_r = round(o2c - rt_cost, 6)
                name = str(it.get("name") or (latest_prices.get(code) or {}).get("name") or "")
                items_out.append(
                    {
                        "date": date_str,
                        "mode": mode,
                        "code": code,
                        "name": name,
                        "open": o_val,
                        "high": _safe_float(it.get("high")),
                        "low": _safe_float(it.get("low")),
                        "close": c_val,
                        "open_to_close_ret_pct": round(o2c * 100, 2) if o2c is not None else None,
                        "close_to_close_ret_pct": round(c2c * 100, 2) if c2c is not None else None,
                        "net_ret_pct": round(net_r * 100, 2) if net_r is not None else None,
                        "verdict": str(it.get("verdict") or "無法確認"),
                        "source": "audit_metrics",
                    }
                )
            return items_out

    # 2. 早期歸檔（尚無 audit_metrics JSON）：用當日官方收盤事實 OHLC 計算
    for code in codes:
        ohlc = close_ohlc.get(code)
        name = str(
            (ohlc or {}).get("name")
            or (latest_prices.get(code) or {}).get("name")
            or ""
        )
        o_val = _safe_float((ohlc or {}).get("open"))
        h_val = _safe_float((ohlc or {}).get("high"))
        l_val = _safe_float((ohlc or {}).get("low"))
        c_val = _safe_float((ohlc or {}).get("close"))
        prev_c = _safe_float((ohlc or {}).get("prev_close"))
        chg_pct = _safe_float((ohlc or {}).get("change_pct"))

        o2c = (c_val - o_val) / o_val if (o_val and o_val > 0 and c_val is not None) else None
        if prev_c and prev_c > 0 and c_val is not None:
            c2c = (c_val - prev_c) / prev_c
        elif chg_pct is not None:
            c2c = chg_pct / 100.0
        else:
            c2c = None

        net_r = (o2c - rt_cost) if o2c is not None else None
        if o2c is None:
            verdict = "無法確認"
        elif o2c >= 0.02:
            verdict = "收盤站穩"
        elif o2c > 0:
            verdict = "盤中突破"
        elif o2c > -0.02:
            verdict = "觸發未守"
        else:
            verdict = "失效"

        items_out.append(
            {
                "date": date_str,
                "mode": mode,
                "code": code,
                "name": name,
                "open": o_val,
                "high": h_val,
                "low": l_val,
                "close": c_val,
                "open_to_close_ret_pct": round(o2c * 100, 2) if o2c is not None else None,
                "close_to_close_ret_pct": round(c2c * 100, 2) if c2c is not None else None,
                "net_ret_pct": round(net_r * 100, 2) if net_r is not None else None,
                "verdict": verdict,
                "source": "close_facts_ohlc",
            }
        )
    return items_out


def build_paper_ledger(
    premarket_repo: str = DEFAULT_PREMARKET_REPO,
    postmarket_repo: str = DEFAULT_POSTMARKET_REPO,
    premarket_dir: Path | None = None,
    postmarket_dir: Path | None = None,
    snapshot_path: Path = LATEST_SNAPSHOT_PATH,
    max_days: int = 60,
) -> dict[str, Any]:
    """整合盤前／盤後歸檔報告與最新官方收盤，建立模擬帳本 JSON。"""
    latest_prices, snapshot_date = load_latest_twse_prices(snapshot_path)

    pre_dates = _list_repo_report_dates(premarket_repo, premarket_dir)
    post_dates = _list_repo_report_dates(postmarket_repo, postmarket_dir)
    all_dates = sorted(set(pre_dates) | set(post_dates))
    if len(all_dates) > max_days:
        all_dates = all_dates[-max_days:]

    pre_date_set = set(pre_dates)
    post_date_set = set(post_dates)

    # 逐日彙整稽核紀錄、個股收盤價歷史與 TAIEX 走勢
    daily_audit_logs: list[dict[str, Any]] = []
    stock_close_history: dict[str, dict[str, float]] = {}  # code -> {date: close}
    taiex_history: dict[str, float] = {}
    daily_swing_entries: dict[str, list[dict[str, Any]]] = {}
    latest_candidates_payload: dict[str, Any] | None = None
    latest_watchlist_date = ""
    latest_watchlist_data: dict[str, Any] | None = None

    for d in all_dates:
        wl = _load_report_json(premarket_repo, premarket_dir, d, f"watchlist_{d}.json") if d in pre_date_set else None
        close_facts = (
            _load_report_json(postmarket_repo, postmarket_dir, d, f"twse_close_facts_{d}.json")
            if d in post_date_set
            else None
        )
        audit_metrics = (
            _load_report_json(postmarket_repo, postmarket_dir, d, f"audit_metrics_{d}.json")
            if d in post_date_set
            else None
        )
        post_cands = (
            _load_report_json(postmarket_repo, postmarket_dir, d, f"postmarket_candidates_{d}.json")
            if d in post_date_set
            else None
        )

        if isinstance(post_cands, dict):
            latest_candidates_payload = {"date": d, "source": "postmarket_candidates", "data": post_cands}

        close_ohlc = _extract_close_ohlc_map(close_facts)
        for code, info in close_ohlc.items():
            if info.get("close") is not None and info["close"] > 0:
                stock_close_history.setdefault(code, {})[d] = info["close"]

        taiex_c, _ = _extract_taiex_info(close_facts)
        if taiex_c is not None and taiex_c > 0:
            taiex_history[d] = taiex_c

        if isinstance(wl, dict):
            latest_watchlist_date = d
            latest_watchlist_data = wl
            swing_codes = _extract_codes(wl.get("swing"))
            daytrade_codes = _extract_codes(wl.get("daytrade"))

            swing_items = _normalize_audit_items(d, "swing", swing_codes, audit_metrics, close_ohlc, latest_prices)
            dt_items = _normalize_audit_items(d, "daytrade", daytrade_codes, audit_metrics, close_ohlc, latest_prices)

            daily_audit_logs.extend(swing_items)
            daily_audit_logs.extend(dt_items)

            # 記錄有官方開盤價的波段訊號作為模擬建倉候選
            valid_swing = [
                it for it in swing_items if it.get("open") is not None and it["open"] > 0
            ]
            if valid_swing:
                daily_swing_entries[d] = valid_swing

    # 計算模擬帳本淨值曲線（20 日等權持有波段模擬單 vs TAIEX）
    trading_dates = sorted(set(daily_swing_entries.keys()) | set(taiex_history.keys()))
    open_positions: list[dict[str, Any]] = []
    closed_positions: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []

    taiex_base: float | None = None
    for d in trading_dates:
        if d in taiex_history and taiex_base is None:
            taiex_base = taiex_history[d]

    portfolio_equity = INITIAL_CAPITAL_TWD
    prev_day_equity = INITIAL_CAPITAL_TWD
    active_cohorts: list[dict[str, Any]] = []

    for idx, d in enumerate(trading_dates):
        # 1. 今日開盤新進場波段部位（若該日有有效開盤價的波段訊號）
        entries = daily_swing_entries.get(d) or []
        if entries:
            for item in entries:
                active_cohorts.append(
                    {
                        "entry_date": d,
                        "entry_idx": idx,
                        "code": item["code"],
                        "name": item["name"],
                        "entry_price": item["open"],
                        "last_price": item.get("close") or item["open"],
                        "days_held": 1,
                        "status": "OPEN",
                    }
                )

        # 2. 更新所有活躍持股的當日收盤價並結算期滿（20 交易日）部位
        still_open: list[dict[str, Any]] = []
        day_rets: list[float] = []
        for pos in active_cohorts:
            code = pos["code"]
            px = stock_close_history.get(code, {}).get(d)
            if px is None and d == trading_dates[-1]:
                lp = latest_prices.get(code, {}).get("close")
                if lp is not None and lp > 0:
                    px = lp
            if px is not None and px > 0:
                prev_px = pos["last_price"] if pos["entry_date"] != d else pos["entry_price"]
                if prev_px and prev_px > 0:
                    gross_step = (px - prev_px) / prev_px
                    # 進場當日先預扣半邊成本、期滿出場扣另半邊成本
                    cost_adj = (SWING_ROUND_TRIP_COST / 2.0) if pos["entry_date"] == d else 0.0
                    day_rets.append(gross_step - cost_adj)
                pos["last_price"] = px

            pos["days_held"] = idx - pos["entry_idx"] + 1
            if pos["days_held"] >= HOLDING_HORIZON_DAYS:
                gross_total = (pos["last_price"] - pos["entry_price"]) / pos["entry_price"]
                net_total = gross_total - SWING_ROUND_TRIP_COST
                pos["exit_date"] = d
                pos["status"] = "CLOSED_20D"
                pos["net_return_pct"] = round(net_total * 100, 2)
                closed_positions.append(pos)
            else:
                still_open.append(pos)

        active_cohorts = still_open
        avg_day_ret = (sum(day_rets) / len(day_rets)) if day_rets else 0.0
        portfolio_equity = round(portfolio_equity * (1.0 + avg_day_ret), 2)

        taiex_px = taiex_history.get(d)
        taiex_equity = (
            round(INITIAL_CAPITAL_TWD * (taiex_px / taiex_base), 2)
            if (taiex_px and taiex_base and taiex_base > 0)
            else None
        )

        equity_curve.append(
            {
                "date": d,
                "portfolio_equity": portfolio_equity,
                "portfolio_cum_ret_pct": round((portfolio_equity / INITIAL_CAPITAL_TWD - 1.0) * 100, 2),
                "taiex_close": taiex_px,
                "taiex_equity": taiex_equity,
                "taiex_cum_ret_pct": (
                    round((taiex_equity / INITIAL_CAPITAL_TWD - 1.0) * 100, 2)
                    if taiex_equity is not None
                    else None
                ),
                "day_return_pct": round(avg_day_ret * 100, 2),
                "active_positions": len(active_cohorts),
            }
        )
        prev_day_equity = portfolio_equity

    # 整理目前活躍模擬持股（以最新快照價做最終 Mark-to-Market）
    for pos in active_cohorts:
        code = pos["code"]
        latest_info = latest_prices.get(code) or {}
        mtm_px = latest_info.get("close") or pos["last_price"]
        gross_ret = (mtm_px - pos["entry_price"]) / pos["entry_price"] if pos["entry_price"] > 0 else 0.0
        est_net_ret = gross_ret - SWING_ROUND_TRIP_COST
        open_positions.append(
            {
                "code": code,
                "name": pos["name"] or latest_info.get("name") or "",
                "entry_date": pos["entry_date"],
                "entry_price": round(pos["entry_price"], 2),
                "latest_price": round(mtm_px, 2),
                "days_held": pos["days_held"],
                "horizon_days": HOLDING_HORIZON_DAYS,
                "gross_return_pct": round(gross_ret * 100, 2),
                "est_net_return_pct": round(est_net_ret * 100, 2),
                "status": "OPEN",
            }
        )
    # 依進場日新到舊、代號排序
    open_positions.sort(key=lambda x: (x["entry_date"], x["code"]), reverse=True)

    # 彙總統計 KPI
    swing_audited = [x for x in daily_audit_logs if x["mode"] == "swing" and x["net_ret_pct"] is not None]
    dt_audited = [x for x in daily_audit_logs if x["mode"] == "daytrade" and x["net_ret_pct"] is not None]

    swing_win_rate = (
        round(sum(1 for x in swing_audited if x["net_ret_pct"] > 0) / len(swing_audited) * 100, 1)
        if swing_audited
        else None
    )
    swing_avg_net = (
        round(sum(x["net_ret_pct"] for x in swing_audited) / len(swing_audited), 2)
        if swing_audited
        else None
    )
    dt_win_rate = (
        round(sum(1 for x in dt_audited if x["net_ret_pct"] > 0) / len(dt_audited) * 100, 1)
        if dt_audited
        else None
    )
    dt_avg_net = (
        round(sum(x["net_ret_pct"] for x in dt_audited) / len(dt_audited), 2)
        if dt_audited
        else None
    )

    last_curve = equity_curve[-1] if equity_curve else None
    total_ret_pct = last_curve["portfolio_cum_ret_pct"] if last_curve else 0.0
    taiex_ret_pct = last_curve["taiex_cum_ret_pct"] if last_curve else None
    excess_ret_pct = (
        round(total_ret_pct - taiex_ret_pct, 2) if taiex_ret_pct is not None else None
    )

    # 整理最新候選清單（優先使用 postmarket_candidates，否則取最新 premarket watchlist）
    latest_candidates: dict[str, Any] = {
        "as_of_date": "",
        "source": "none",
        "regime_status": "未判定",
        "swing": [],
        "daytrade": [],
        "daytrade_policy": "watchlist_only_no_auto_trade",
    }
    if latest_candidates_payload:
        pdata = latest_candidates_payload["data"]
        latest_candidates["as_of_date"] = latest_candidates_payload["date"]
        latest_candidates["source"] = "postmarket_candidates"
        latest_candidates["regime_status"] = str(
            (pdata.get("regime") or {}).get("mode")
            or pdata.get("regime_mode")
            or "量化體制評估"
        )
        sw_raw = pdata.get("swing_candidates") or (pdata.get("swing") or {}).get("candidates") or []
        dt_raw = pdata.get("daytrade_candidates") or (pdata.get("daytrade") or {}).get("candidates") or []
        def _attach_optional_chip_meta(entry: dict[str, Any], src: dict[str, Any]) -> dict[str, Any]:
            for key in ("main_force_5d_lots", "main_force_streak_days", "whale_400_cum_lots"):
                if key in src and src[key] is not None:
                    val = _safe_float(src[key])
                    if val is not None:
                        entry[key] = int(round(val))
            if "whale_400_cum_diff_pp" in src and src["whale_400_cum_diff_pp"] is not None:
                val = _safe_float(src["whale_400_cum_diff_pp"])
                if val is not None:
                    entry["whale_400_cum_diff_pp"] = round(val, 2)
            return entry

        for item in sw_raw if isinstance(sw_raw, list) else []:
            if isinstance(item, dict) and item.get("code"):
                c = str(item["code"])
                lp = latest_prices.get(c) or {}
                entry = {
                    "code": c,
                    "name": str(item.get("name") or lp.get("name") or ""),
                    "close": _safe_float(item.get("close")) or lp.get("close"),
                    "score": _safe_float(item.get("score")),
                    "strategy": "sw_sector_flow_20d_k5",
                }
                latest_candidates["swing"].append(_attach_optional_chip_meta(entry, item))
        for item in dt_raw if isinstance(dt_raw, list) else []:
            if isinstance(item, dict) and item.get("code"):
                c = str(item["code"])
                lp = latest_prices.get(c) or {}
                entry = {
                    "code": c,
                    "name": str(item.get("name") or lp.get("name") or ""),
                    "close": _safe_float(item.get("close")) or lp.get("close"),
                    "score": _safe_float(item.get("score")),
                    "strategy": "dt_selective_regime_k3 (Watchlist-Only)",
                }
                latest_candidates["daytrade"].append(_attach_optional_chip_meta(entry, item))
    elif latest_watchlist_data:
        latest_candidates["as_of_date"] = latest_watchlist_date
        latest_candidates["source"] = "premarket_watchlist"
        latest_candidates["regime_status"] = "盤前歸檔清單（待新版盤後執行後自動升級為量化評分）"
        for c in _extract_codes(latest_watchlist_data.get("swing")):
            lp = latest_prices.get(c) or {}
            latest_candidates["swing"].append(
                {
                    "code": c,
                    "name": lp.get("name") or "",
                    "close": lp.get("close"),
                    "score": None,
                    "strategy": "sw_sector_flow_20d_k5",
                }
            )
        for c in _extract_codes(latest_watchlist_data.get("daytrade")):
            lp = latest_prices.get(c) or {}
            latest_candidates["daytrade"].append(
                {
                    "code": c,
                    "name": lp.get("name") or "",
                    "close": lp.get("close"),
                    "score": None,
                    "strategy": "dt_selective_regime_k3 (Watchlist-Only)",
                }
            )

    # 稽核日誌依日期新到舊排序
    daily_audit_logs.sort(key=lambda x: (x["date"], x["mode"], x["code"]), reverse=True)

    return {
        "schema_version": "1.0",
        "generated_at_taipei": datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M Asia/Taipei"),
        "snapshot_trade_date": snapshot_date,
        "sources": {
            "premarket_repo": premarket_repo,
            "postmarket_repo": postmarket_repo,
            "premarket_days_synced": len(pre_dates),
            "postmarket_days_synced": len(post_dates),
            "tracked_dates": all_dates,
        },
        "summary": {
            "initial_capital_twd": INITIAL_CAPITAL_TWD,
            "current_equity_twd": last_curve["portfolio_equity"] if last_curve else INITIAL_CAPITAL_TWD,
            "total_return_pct": total_ret_pct,
            "taiex_return_pct": taiex_ret_pct,
            "excess_return_pct": excess_ret_pct,
            "tracked_days": len(equity_curve),
            "active_positions_count": len(open_positions),
            "closed_positions_count": len(closed_positions),
            "audited_swing_count": len(swing_audited),
            "swing_win_rate_pct": swing_win_rate,
            "swing_avg_net_ret_pct": swing_avg_net,
            "audited_daytrade_count": len(dt_audited),
            "daytrade_win_rate_pct": dt_win_rate,
            "daytrade_avg_net_ret_pct": dt_avg_net,
            "cost_assumptions": {
                "swing_round_trip_pct": round(SWING_ROUND_TRIP_COST * 100, 4),
                "daytrade_round_trip_pct": round(DAYTRADE_ROUND_TRIP_COST * 100, 4),
                "holding_horizon_days": HOLDING_HORIZON_DAYS,
            },
        },
        "equity_curve": equity_curve,
        "active_positions": open_positions,
        "closed_positions": closed_positions[-50:],
        "latest_candidates": latest_candidates,
        "daily_audit_logs": daily_audit_logs[:200],
        "oos_reference": OOS_REFERENCE,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="同步盤前／盤後選股報告並建立 TWSE Pulse 模擬帳本 JSON")
    parser.add_argument("--premarket-repo", default=DEFAULT_PREMARKET_REPO)
    parser.add_argument("--postmarket-repo", default=DEFAULT_POSTMARKET_REPO)
    parser.add_argument("--premarket-dir", type=Path, default=None, help="本地盤前 reports/ 目錄（可選，供離線測試）")
    parser.add_argument("--postmarket-dir", type=Path, default=None, help="本地盤後 reports/ 目錄（可選，供離線測試）")
    parser.add_argument("--snapshot", type=Path, default=LATEST_SNAPSHOT_PATH)
    parser.add_argument("--out", type=Path, default=OUT_LEDGER_PATH)
    parser.add_argument("--max-days", type=int, default=60)
    args = parser.parse_args()

    ledger = build_paper_ledger(
        premarket_repo=args.premarket_repo,
        postmarket_repo=args.postmarket_repo,
        premarket_dir=args.premarket_dir,
        postmarket_dir=args.postmarket_dir,
        snapshot_path=args.snapshot,
        max_days=args.max_days,
    )

    if not ledger["sources"]["tracked_dates"] and args.out.exists():
        try:
            existing = json.loads(args.out.read_text(encoding="utf-8"))
            if (existing.get("sources") or {}).get("tracked_dates"):
                print(
                    f"⚠️ 本次未能取得任何遠端報告日期，保留既有模擬帳本：{args.out}"
                )
                return 0
        except Exception:
            pass

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")

    s = ledger["summary"]
    print(
        f"✅ 模擬帳本已更新：{args.out} "
        f"(追蹤 {s['tracked_days']} 日｜淨值 NT$ {s['current_equity_twd']:,.0f} "
        f"({s['total_return_pct']:+.2f}%)｜活躍部位 {s['active_positions_count']} 筆｜"
        f"波段稽核 {s['audited_swing_count']} 筆)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
