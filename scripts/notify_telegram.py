#!/usr/bin/env python3
"""讀取 public/data/meta.json 並於每日盤前／盤後同步後推播 TWSE Pulse 摘要至 Telegram。"""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
META_PATH = PROJECT_ROOT / "public" / "data" / "meta.json"


CORE_TWSE_ENDPOINTS = (
    "STOCK_DAY_ALL",
    "BWIBBU_ALL",
    "STOCK_DAY_AVG_ALL",
    "FMTQIK",
    "MI_INDEX",
    "T86",
)


def build_message(meta: dict, pulse_url: str) -> str:
    session_label = meta.get("session_label", "每日同步")
    updated = meta.get("updated_at_taipei", "--")
    trade_date = meta.get("trade_date", "--")
    t86_date = meta.get("t86_date", "--")
    taiex = meta.get("taiex", "--")
    chg = meta.get("taiex_change", "--")
    val_bn = meta.get("trade_value_billion_twd")
    val_str = f"{val_bn:,.2f} 億元" if isinstance(val_bn, (int, float)) else "無法確認"
    counts = meta.get("endpoint_counts") or {}
    ok_eps = sum(1 for k in CORE_TWSE_ENDPOINTS if isinstance(counts.get(k), int) and counts[k] > 0)
    tpex_quotes = counts.get("TPEX_QUOTES")
    tpex_preserved = "TPEX_QUOTES" in (meta.get("preserved_endpoints") or [])
    if isinstance(tpex_quotes, int) and tpex_quotes > 0:
        tpex_line = (
            f"🏢 上櫃 TPEx：{tpex_quotes:,} 筆（沿用前次快照）"
            if tpex_preserved
            else f"🏢 上櫃 TPEx：{tpex_quotes:,} 筆"
        )
    else:
        tpex_line = "🏢 上櫃 TPEx：0 筆（尚未同步）"

    lines = [
        f"⚡ TWSE Pulse 平台已更新（{session_label}）",
        f"🕒 同步時間：{updated}",
        f"📅 行情日：{trade_date}｜T86 日：{t86_date}",
        f"📈 加權指數：{taiex}（漲跌 {chg}）｜成交金額：{val_str}",
        f"🛰️ 官方端點狀態：{ok_eps}/6 正常（上市個股 {meta.get('stock_count', 0)} 筆）",
        tpex_line,
    ]

    top_both = meta.get("top_both_buy_5") or []
    if top_both:
        lines.append("\n🔥 T86 土洋合買焦點（外資>0、投信>0、合計≥500張）：")
        for s in top_both:
            lines.append(
                f"• {s['code']} {s['name']}｜三大法人 +{s['total_lots']:,} 張（外資 +{s['foreign_lots']:,}／投信 +{s['trust_lots']:,}）"
            )

    top_smart = meta.get("top_smart_money_5") or []
    if top_smart:
        lines.append("\n💎 主力＋大戶累積買進焦點（Top 5）：")
        for s in top_smart[:5]:
            name_part = f" {s['name']}" if s.get("name") else ""
            mf_lots = int(s.get("mf_5d_lots", 0))
            streak = int(s.get("mf_streak_days", 0))
            streak_part = f"（連{streak}買）" if streak > 0 else ""
            w400_pp = s.get("w400_cum_pp")
            whale_part = f"｜大戶 {w400_pp:+.2f}pp" if isinstance(w400_pp, (int, float)) else ""
            lines.append(
                f"• {s['code']}{name_part}｜主力5日 {mf_lots:+,} 張{streak_part}{whale_part}"
            )

    if pulse_url:
        lines.append(f"\n🔗 開啟 TWSE Pulse 儀表板：{pulse_url}")

    lines.append("\n⚠️ 內容僅供研究參考，投資人應自行評估風險")
    return "\n".join(lines)


def main() -> int:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    pulse_url = os.getenv("TWSE_PULSE_URL", "").strip()

    if not META_PATH.exists():
        print("找不到 public/data/meta.json，略過 Telegram 推播。")
        return 0

    meta = json.loads(META_PATH.read_text(encoding="utf-8"))
    text = build_message(meta, pulse_url)

    if not token or not chat_id:
        print("未設定 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID，以下為預覽訊息：\n" + text)
        return 0

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text[:4000],
        "disable_web_page_preview": False,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            print("Telegram 推播結果:", json.dumps(res, ensure_ascii=False))
    except urllib.error.HTTPError as exc:
        print(f"Telegram 推播失敗 HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:300]}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
