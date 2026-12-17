"""Unit and regression tests for parseT86Raw() in public/index.html.

Extracts the actual `parseNum` and `parseT86Raw` implementations from
`public/index.html` and executes them in Node.js so tests exercise the exact
frontend logic without duplicating it.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "public" / "index.html"
LATEST_JSON = ROOT / "public" / "data" / "latest.json"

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


def _extract_js_function(source: str, func_name: str) -> str:
    """Extract a top-level/inline JS `function <func_name>(...) { ... }` block."""
    match = re.search(rf"\bfunction\s+{re.escape(func_name)}\s*\(", source)
    if not match:
        raise AssertionError(f"Could not locate `function {func_name}` in {INDEX_HTML}")

    brace_start = source.find("{", match.end())
    if brace_start < 0:
        raise AssertionError(f"Could not locate opening brace for `function {func_name}`")

    depth = 0
    in_single = False
    in_double = False
    in_template = False
    in_line_comment = False
    in_block_comment = False
    i = brace_start
    n = len(source)

    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if in_single:
            if ch == "\\":
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue
        if in_template:
            if ch == "\\":
                i += 2
                continue
            if ch == "`":
                in_template = False
            i += 1
            continue

        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "'":
            in_single = True
            i += 1
            continue
        if ch == '"':
            in_double = True
            i += 1
            continue
        if ch == "`":
            in_template = True
            i += 1
            continue

        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[match.start() : i + 1]
        i += 1

    raise AssertionError(f"Unbalanced braces while extracting `function {func_name}`")


def _run_parse_t86_raw(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Execute the real `parseNum` + `parseT86Raw` from `public/index.html` in Node."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    js_parse_num = _extract_js_function(html, "parseNum")
    js_parse_t86 = _extract_js_function(html, "parseT86Raw")

    runner = (
        f"{js_parse_num}\n\n"
        f"{js_parse_t86}\n\n"
        "const fs = require('fs');\n"
        "const input = JSON.parse(fs.readFileSync(0, 'utf8'));\n"
        "const result = Object.fromEntries(parseT86Raw(input).entries());\n"
        "process.stdout.write(JSON.stringify(result));\n"
    )
    proc = subprocess.run(
        ["node", "-e", runner],
        input=json.dumps(payload, ensure_ascii=False),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(proc.stdout)


def test_parse_t86_raw_official_19_col_schema_excludes_foreign_dealer() -> None:
    """Column [7] (外資自營商買賣超股數) must never shadow column [11] (自營商買賣超股數)."""
    payload = {
        "fields": TWSE_T86_19_FIELDS,
        "data": [
            [
                "00406A",
                "主動中信台灣收益",
                "70,000,000",
                "5,775,126",
                "64,224,874",
                "0",
                "0",
                "0",  # [7] 外資自營商買賣超股數
                "0",
                "0",
                "0",  # [10] 投信買賣超股數
                "9,121,114",  # [11] 自營商買賣超股數
                "400,000",
                "6,000",
                "394,000",  # [14] 自營商買賣超股數(自行買賣)
                "9,000,000",
                "272,886",
                "8,727,114",  # [17] 自營商買賣超股數(避險)
                "73,345,988",  # [18] 三大法人買賣超股數
            ],
            [
                "2330",
                "台積電",
                "10,000,000",
                "9,500,000",
                "500,000",
                "120,000",
                "20,000",
                "100,000",  # [7] non-zero 外資自營商買賣超股數
                "300,000",
                "100,000",
                "200,000",  # [10] 投信買賣超股數
                "782,404",  # [11] 自營商買賣超股數
                "500,000",
                "130,800",
                "369,200",  # [14] 自行買賣
                "600,000",
                "186,796",
                "413,204",  # [17] 避險
                "1,582,404",  # [18] 三大法人買賣超股數
            ],
        ],
    }

    parsed = _run_parse_t86_raw(payload)

    etf = parsed["00406A"]
    assert etf["foreignDealerShares"] == 0
    assert etf["dealerShares"] == 9_121_114
    assert etf["dealerLots"] == pytest.approx(9121.114)
    assert etf["dealerSelfShares"] == 394_000
    assert etf["dealerHedgeShares"] == 8_727_114
    assert etf["dealerShares"] == etf["dealerSelfShares"] + etf["dealerHedgeShares"]

    tsmc = parsed["2330"]
    assert tsmc["foreignExShares"] == 500_000
    assert tsmc["foreignDealerShares"] == 100_000
    assert tsmc["foreignShares"] == 600_000
    assert tsmc["dealerShares"] == 782_404
    assert tsmc["dealerShares"] == tsmc["dealerSelfShares"] + tsmc["dealerHedgeShares"]
    assert tsmc["instTotalShares"] == 1_582_404


@pytest.mark.parametrize(
    "dealer_total_header",
    [
        "自營商買賣超股數(合計)",
        "自營商買賣超股數（合計）",
        " 自營商 買賣超股數 ",
        "自營商買賣超股數(總計)",
    ],
)
def test_parse_t86_raw_variant_dealer_total_headers(dealer_total_header: str) -> None:
    """Variant total headers (half/full-width parens, spaces, fallback) resolve past 外資自營商."""
    fields = [
        "證券代號",
        "證券名稱",
        "外陸資買賣超股數(不含外資自營商)",
        " 外資自營商 買賣超股數 ",
        "外陸資自營商買賣超股數",
        "投信買賣超股數",
        dealer_total_header,
        "自營商買賣超股數(自行買賣)",
        "自營商買賣超股數(避險)",
        "三大法人買賣超股數",
    ]
    payload = {
        "fields": fields,
        "data": [
            [
                "00685L",
                "群益臺灣加權正2",
                "-2,368,200",
                "0",
                "0",
                "0",
                "-12,345,000",
                "-1,265,000",
                "-11,080,000",
                "-14,713,200",
            ]
        ],
    }

    parsed = _run_parse_t86_raw(payload)
    row = parsed["00685L"]
    assert row["dealerShares"] == -12_345_000
    assert row["dealerLots"] == pytest.approx(-12345.0)
    assert row["dealerSelfShares"] == -1_265_000
    assert row["dealerHedgeShares"] == -11_080_000
    assert row["dealerShares"] == row["dealerSelfShares"] + row["dealerHedgeShares"]


def test_parse_t86_raw_missing_dealer_total_column_falls_back_to_self_plus_hedge() -> None:
    """When no domestic dealer total column exists, fall back cleanly to self + hedge."""
    payload = {
        "fields": [
            "證券代號",
            "證券名稱",
            "外陸資買賣超股數(不含外資自營商)",
            "外資自營商買賣超股數",
            "投信買賣超股數",
            "自營商買賣超股數(自行買賣)",
            "自營商買賣超股數(避險)",
            "三大法人買賣超股數",
        ],
        "data": [
            [
                "2317",
                "鴻海",
                "+1,000,000",
                "50,000",
                "--",
                "-2,500,000",
                "4,250,000",
                "2,800,000",
            ]
        ],
    }

    parsed = _run_parse_t86_raw(payload)
    row = parsed["2317"]
    assert row["foreignDealerShares"] == 50_000
    assert row["trustShares"] == 0
    assert row["dealerSelfShares"] == -2_500_000
    assert row["dealerHedgeShares"] == 4_250_000
    assert row["dealerShares"] == 1_750_000
    assert row["dealerLots"] == pytest.approx(1750.0)


def test_parse_t86_raw_latest_json_reconciles_dealer_amount_and_totals() -> None:
    """End-to-end reconciliation against public/data/latest.json T86 + STOCK_DAY_ALL."""
    snap = json.loads(LATEST_JSON.read_text(encoding="utf-8"))
    t86_raw = snap["raw"]["T86"]
    stock_day_all = snap["raw"]["STOCK_DAY_ALL"]

    # Build close-price lookup mirroring frontend rebuildAllDerivedData()
    close_by_code: dict[str, float] = {}
    for item in stock_day_all:
        code = str(item.get("Code", "")).strip().upper()
        raw_close = str(item.get("ClosingPrice", "")).replace(",", "").strip()
        if code and raw_close and raw_close not in {"--", "-", "N/A"}:
            try:
                close_by_code[code] = float(raw_close)
            except ValueError:
                pass

    parsed = _run_parse_t86_raw(t86_raw)
    assert len(parsed) == len(t86_raw["data"])

    # Aggregate using parsed results
    foreign_lots = sum(t["foreignLots"] for t in parsed.values())
    trust_lots = sum(t["trustLots"] for t in parsed.values())
    dealer_lots = sum(t["dealerLots"] for t in parsed.values())
    inst_total_lots = sum(t["instTotalLots"] for t in parsed.values())

    foreign_val_bil = 0.0
    trust_val_bil = 0.0
    dealer_val_bil = 0.0
    inst_total_val_bil = 0.0
    for code, t in parsed.items():
        close = close_by_code.get(code.upper())
        if close is not None:
            foreign_val_bil += (t["foreignShares"] * close) / 1e8
            trust_val_bil += (t["trustShares"] * close) / 1e8
            dealer_val_bil += (t["dealerShares"] * close) / 1e8
            inst_total_val_bil += (t["instTotalShares"] * close) / 1e8

    # Direct reference calculation from exact column 11 ("自營商買賣超股數")
    fields = [str(f or "").replace(" ", "") for f in t86_raw["fields"]]
    assert fields[7] == "外資自營商買賣超股數"
    assert fields[11] == "自營商買賣超股數"

    ref_dealer_lots = 0.0
    ref_dealer_val_bil = 0.0
    for row in t86_raw["data"]:
        code = str(row[0] or "").strip()
        if not code:
            continue
        shares = float(str(row[11]).replace(",", "").strip() or "0")
        ref_dealer_lots += shares / 1000.0
        close = close_by_code.get(code.upper())
        if close is not None:
            ref_dealer_val_bil += (shares * close) / 1e8

    assert dealer_lots != 0
    assert abs(dealer_val_bil) > 0.1
    assert dealer_lots == pytest.approx(ref_dealer_lots, abs=1e-6)
    assert dealer_val_bil == pytest.approx(ref_dealer_val_bil, abs=1e-6)
    assert foreign_lots + trust_lots + dealer_lots == pytest.approx(inst_total_lots, abs=1e-3)
    assert foreign_val_bil + trust_val_bil + dealer_val_bil == pytest.approx(
        inst_total_val_bil, abs=1e-3
    )
