"""Frontend JS unit tests for M4 Chip Screener UI & Scoring in public/index.html.

Follows the exact extraction pattern of `tests/test_t86_parsing.py`: extracts real
JavaScript functions from `public/index.html` and executes them in Node.js so
tests exercise the genuine frontend logic without duplication.
"""

from __future__ import annotations

import csv
import io
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "public" / "index.html"


def _extract_js_function(source: str, func_name: str) -> str:
    """Extract a JS `function <func_name>(...) { ... }` block by brace matching."""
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


def _run_node_js(func_names: list[str], body_js: str, payload: Any) -> Any:
    """Extract named JS functions from `public/index.html` and run `body_js` in Node."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    extracted = "\n\n".join(_extract_js_function(html, name) for name in func_names)
    runner = (
        f"{extracted}\n\n"
        "const fs = require('fs');\n"
        "const input = JSON.parse(fs.readFileSync(0, 'utf8'));\n"
        f"{body_js}\n"
    )
    proc = subprocess.run(
        ["node", "-e", runner],
        input=json.dumps(payload, ensure_ascii=False),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _base_stock(**overrides: Any) -> dict[str, Any]:
    stock: dict[str, Any] = {
        "code": "2330",
        "name": "台積電",
        "close": 100.0,
        "open": 98.0,
        "change": 2.5,
        "changePct": 2.56,
        "isExDiv": False,
        "volumeLots": 12000,
        "pe": 14.0,
        "yield": 4.8,
        "pb": 1.5,
        "monthlyAvg": 96.0,
        "monthlyBias": 4.17,
        "hasT86": True,
        "foreignLots": 900,
        "trustLots": 400,
        "dealerLots": 100,
        "instTotalLots": 1400,
        "instVolRatio": 11.7,
        "hasMainForce": True,
        "mainForce5dLots": 2800,
        "mainForce10dLots": 4200,
        "mainForce5dConcPct": 16.0,
        "mainForceBuyDays5d": 5,
        "mainForceStreakDays": 4,
        "margin5dDiffLots": -450,
        "foreign5dLots": 1800,
        "trust5dLots": 900,
        "hasTdcc": True,
        "whale400Pct": 68.5,
        "whale4001wPp": 0.65,
        "whale400CumDiffPp": 1.85,
        "whale400CumLots": 4200,
        "whale1000Pct": 55.2,
        "whale1000CumDiffPp": 1.1,
        "whale1000CumLots": 2500,
        "retailLt50CumDiffPp": -1.2,
        "holdersCumDiff": -850,
        "whaleStreakWeeks": 3,
        "tdccAnomaly": False,
    }
    stock.update(overrides)
    return stock


def test_compute_stock_score_full_mode_resonance_vs_antitrap() -> None:
    """Main-force + whale resonance must outscore a 1-day T86 spike with negative 5D main-force."""
    resonance = _base_stock(code="2330")
    fakeout = _base_stock(
        code="2317",
        # Same strong 1-day T86 & price action, but negative 5D main-force & no whale buying
        mainForce5dLots=-1200,
        mainForce10dLots=-2000,
        mainForce5dConcPct=-8.0,
        mainForceBuyDays5d=1,
        mainForceStreakDays=1,
        margin5dDiffLots=900,
        foreign5dLots=-1000,
        trust5dLots=-200,
        whale400CumDiffPp=-0.4,
        whale1000CumDiffPp=-0.2,
        whaleStreakWeeks=0,
        retailLt50CumDiffPp=0.5,
        holdersCumDiff=400,
    )

    out = _run_node_js(
        ["computeStockScore"],
        """
        const resA = computeStockScore(input.resonance, true, true, true);
        const resB = computeStockScore(input.fakeout, true, true, true);
        process.stdout.write(JSON.stringify({ resA, resB }));
        """,
        {"resonance": resonance, "fakeout": fakeout},
    )

    res_a = out["resA"]
    res_b = out["resB"]

    assert sum(b["max"] for b in res_a["breakdown"]) == 100
    assert sum(b["max"] for b in res_b["breakdown"]) == 100
    assert res_a["total"] > res_b["total"] + 35

    # Verify anti-trap guard capped 1-day T86 score to <= 2 for fakeout
    t86_a = next(b for b in res_a["breakdown"] if "T86" in b["label"])
    t86_b = next(b for b in res_b["breakdown"] if "T86" in b["label"])
    assert t86_a["val"] >= 8
    assert t86_b["val"] <= 2


def test_compute_stock_score_tdcc_anomaly_gets_zero_whale_points() -> None:
    """Corporate-action / ETF `tdccAnomaly: true` must yield 0 whale accumulation points."""
    clean = _base_stock(tdccAnomaly=False, whale400CumDiffPp=3.5, whale1000CumDiffPp=2.0)
    anomaly = _base_stock(tdccAnomaly=True, whale400CumDiffPp=57.1, whale1000CumDiffPp=40.0)

    out = _run_node_js(
        ["computeStockScore"],
        """
        const cleanRes = computeStockScore(input.clean, true, true, true);
        const anomalyRes = computeStockScore(input.anomaly, true, true, true);
        process.stdout.write(JSON.stringify({ cleanRes, anomalyRes }));
        """,
        {"clean": clean, "anomaly": anomaly},
    )

    whale_clean = next(b for b in out["cleanRes"]["breakdown"] if "TDCC" in b["label"])
    whale_anom = next(b for b in out["anomalyRes"]["breakdown"] if "TDCC" in b["label"])
    assert whale_clean["val"] == 20
    assert whale_anom["val"] == 0
    assert out["cleanRes"]["total"] - out["anomalyRes"]["total"] == 20


@pytest.mark.parametrize(
    "flags",
    [
        (True, True, True),
        (True, True, False),
        (True, False, True),
        (True, False, False),
        (False, False, True),
        (False, False, False),
    ],
)
def test_compute_stock_score_fallback_modes_scale_to_100(flags: tuple[bool, bool, bool]) -> None:
    """All partial/offline data combinations must scale breakdown maxes to exact 100."""
    has_t86, has_mf, has_tdcc = flags
    stock = _base_stock(
        hasT86=has_t86,
        hasMainForce=has_mf,
        hasTdcc=has_tdcc,
    )
    out = _run_node_js(
        ["computeStockScore"],
        """
        const res = computeStockScore(input.stock, input.hasT86, input.hasMainForce, input.hasTdcc);
        process.stdout.write(JSON.stringify(res));
        """,
        {"stock": stock, "hasT86": has_t86, "hasMainForce": has_mf, "hasTdcc": has_tdcc},
    )
    assert sum(b["max"] for b in out["breakdown"]) == 100
    assert 0 <= out["total"] <= 100
    assert out["total"] == sum(b["val"] for b in out["breakdown"])
    for b in out["breakdown"]:
        assert 0 <= b["val"] <= b["max"]


def test_get_filtered_stocks_strategies_and_chip_accum_filter() -> None:
    """Verify 3 new strategies, #chipAccumFilter options, and anomaly exclusion."""
    stocks = [
        # 2330: qualifies for smartMoneyResonance, mainForceAccum, whaleAccum, and all chip filters
        _base_stock(
            code="2330",
            name="台積電",
            mainForce5dLots=2200,
            mainForceBuyDays5d=4,
            mainForceStreakDays=4,
            mainForce5dConcPct=12.5,
            whale400CumDiffPp=1.2,
            holdersCumDiff=-500,
            tdccAnomaly=False,
        ),
        # 2303: qualifies for smartMoneyResonance & mf_pos/whale_up/resonance, NOT mainForceAccum (<1000 lots) or whaleAccum (<0.5pp)
        _base_stock(
            code="2303",
            name="聯電",
            mainForce5dLots=450,
            mainForceBuyDays5d=2,
            mainForceStreakDays=2,
            mainForce5dConcPct=4.0,
            whale400CumDiffPp=0.25,
            holdersCumDiff=100,
            tdccAnomaly=False,
        ),
        # 2431: anomaly stock with huge whale delta — MUST be excluded from whaleAccum / smartMoneyResonance / whale_up
        _base_stock(
            code="2431",
            name="聯昌",
            mainForce5dLots=500,
            mainForceBuyDays5d=3,
            mainForceStreakDays=3,
            mainForce5dConcPct=8.0,
            whale400CumDiffPp=57.1,
            holdersCumDiff=-45000,
            tdccAnomaly=True,
        ),
        # 2603: pure whaleAccum (no positive main-force)
        _base_stock(
            code="2603",
            name="長榮",
            mainForce5dLots=-300,
            mainForceBuyDays5d=1,
            mainForceStreakDays=0,
            mainForce5dConcPct=-3.0,
            whale400CumDiffPp=0.85,
            holdersCumDiff=-120,
            tdccAnomaly=False,
        ),
    ]

    out = _run_node_js(
        ["isCommonStockCode", "getFilteredStocks"],
        """
        const state = {
          stocks: input.stocks,
          screener: {
            commonOnly: true,
            strategy: 'all',
            search: '',
            minVolumeLots: 0,
            minYield: 0,
            chipAccumFilter: 'all',
            sortField: 'mainForce5dLots',
            sortDir: 'desc',
          },
        };
        const run = (patch) => {
          Object.assign(state.screener, {
            strategy: 'all',
            chipAccumFilter: 'all',
            sortField: 'mainForce5dLots',
            sortDir: 'desc',
          }, patch);
          return getFilteredStocks().map((s) => s.code);
        };
        process.stdout.write(JSON.stringify({
          smartMoneyResonance: run({ strategy: 'smartMoneyResonance' }),
          mainForceAccum: run({ strategy: 'mainForceAccum' }),
          whaleAccum: run({ strategy: 'whaleAccum' }),
          filter_mf_pos: run({ chipAccumFilter: 'mf_pos' }),
          filter_mf_streak3: run({ chipAccumFilter: 'mf_streak3' }),
          filter_whale_up: run({ chipAccumFilter: 'whale_up' }),
          filter_resonance: run({ chipAccumFilter: 'resonance' }),
          sort_whale_desc: run({ sortField: 'whale400CumDiffPp', sortDir: 'desc' }),
        }));
        """,
        {"stocks": stocks},
    )

    assert out["smartMoneyResonance"] == ["2330", "2303"]
    assert out["mainForceAccum"] == ["2330"]
    assert out["whaleAccum"] == ["2330", "2603"]
    assert out["filter_mf_pos"] == ["2330", "2431", "2303"]
    assert out["filter_mf_streak3"] == ["2330", "2431"]
    assert out["filter_whale_up"] == ["2330", "2303", "2603"]
    assert out["filter_resonance"] == ["2330", "2303"]
    # Anomaly 2431 is treated as null during whale sort and placed last
    assert out["sort_whale_desc"] == ["2330", "2603", "2303", "2431"]


def test_build_stock_insights_resonance_and_antitrap() -> None:
    """Verify smart-money resonance, 1-day fakeout divergence, and retail-washout alerts."""
    resonance = _base_stock(
        mainForce5dLots=1800,
        margin5dDiffLots=-320,
        whale400CumDiffPp=1.25,
        whale400CumLots=2600,
        retailLt50CumDiffPp=-0.9,
        holdersCumDiff=-600,
        tdccAnomaly=False,
    )
    fakeout = _base_stock(
        instTotalLots=1200,
        mainForce5dLots=-950,
        margin5dDiffLots=400,
        whale400CumDiffPp=-0.3,
        tdccAnomaly=True,
    )

    out = _run_node_js(
        ["fmtNum", "fmtInt", "fmtSigned", "fmtSignedLots", "buildStockInsights"],
        """
        process.stdout.write(JSON.stringify({
          resInsights: buildStockInsights(input.resonance),
          fakeInsights: buildStockInsights(input.fakeout),
        }));
        """,
        {"resonance": resonance, "fakeout": fakeout},
    )

    res_text = "\n".join(out["resInsights"])
    assert "主力與大戶雙重累積買進共振" in res_text
    assert "主力吸籌、散戶融資退場" in res_text
    assert "大戶累積買進、散戶退場" in res_text

    fake_text = "\n".join(out["fakeInsights"])
    assert "單日急買與多日主力背離警示" in fake_text
    assert "公司異動" in fake_text


def test_ingest_and_attach_chip_metrics_from_contracts() -> None:
    """Verify ingestTdccPayload, ingestChipAccumPayload, and attachChipMetrics match M2/M4 contract."""
    tdcc_payload = {
        "data_date": "20261211",
        "data_date_iso": "2026-12-11",
        "pit_effective_date": "2026-12-14",
        "base_data_date": "20261127",
        "weeks_window": 3,
        "by_code": {
            "2330": {
                "w400_pct": 72.5,
                "w400_1w_pp": 0.4,
                "w400_cum_pp": 1.35,
                "w400_cum_lots": 3100,
                "w1000_pct": 60.1,
                "w1000_cum_pp": 0.9,
                "w1000_cum_lots": 2100,
                "ret_lt50_pct": 12.2,
                "ret_lt50_cum_pp": -0.8,
                "holders": 1200000,
                "holders_cum_diff": -15000,
                "streak_w": 2,
                "weeks_window": 3,
                "is_anomaly": False,
            }
        },
    }
    chip_history_payload = {
        "updated_at": "2026-12-18T17:48:00+08:00",
        "dates": ["2026-12-12", "2026-12-18"],
        "summary": {
            "window_days": 5,
            "as_of_date": "2026-12-18",
            "by_code": {
                "2330": {
                    "mf_5d_lots": 1950,
                    "mf_10d_lots": 3200,
                    "mf_5d_conc_pct": 11.4,
                    "mf_buy_days_5d": 4,
                    "mf_streak_days": 3,
                    "mg_5d_diff_lots": -210,
                    "f_5d_lots": 1400,
                    "t_5d_lots": 500,
                    "days_count": 5,
                }
            },
        },
    }

    out = _run_node_js(
        ["parseNum", "ingestTdccPayload", "ingestChipAccumPayload", "attachChipMetrics"],
        """
        const state = {
          raw: { CHIP_ACCUM: null },
          tdccMeta: null,
          tdccMap: new Map(),
          chipAccumMeta: null,
          chipAccumMap: new Map(),
        };
        const tdCnt = ingestTdccPayload(input.tdcc);
        const mfCnt = ingestChipAccumPayload(input.chipHistory);
        const attached = attachChipMetrics({ code: '2330' }, '2330');
        process.stdout.write(JSON.stringify({
          tdCnt,
          mfCnt,
          tdccMeta: state.tdccMeta,
          chipAccumMeta: state.chipAccumMeta,
          attached,
        }));
        """,
        {"tdcc": tdcc_payload, "chipHistory": chip_history_payload},
    )

    assert out["tdCnt"] == 1
    assert out["mfCnt"] == 1
    assert out["tdccMeta"]["weeks_window"] == 3
    assert out["chipAccumMeta"]["window_days"] == 5
    att = out["attached"]
    assert att["hasMainForce"] is True
    assert att["mainForce5dLots"] == 1950
    assert att["mainForce10dLots"] == 3200
    assert att["mainForce5dConcPct"] == pytest.approx(11.4)
    assert att["mainForceBuyDays5d"] == 4
    assert att["mainForceStreakDays"] == 3
    assert att["margin5dDiffLots"] == -210
    assert att["hasTdcc"] is True
    assert att["whale400Pct"] == pytest.approx(72.5)
    assert att["whale4001wPp"] == pytest.approx(0.4)
    assert att["whale400CumDiffPp"] == pytest.approx(1.35)
    assert att["whale400CumLots"] == 3100
    assert att["whale1000Pct"] == pytest.approx(60.1)
    assert att["whale1000CumDiffPp"] == pytest.approx(0.9)
    assert att["whale1000CumLots"] == 2100
    assert att["retailLt50CumDiffPp"] == pytest.approx(-0.8)
    assert att["holdersCumDiff"] == -15000
    assert att["whaleStreakWeeks"] == 2
    assert att["tdccAnomaly"] is False


def test_required_dom_ids_and_attributes_present() -> None:
    """Verify all required M4 DOM controls, table sort columns, drawer panel, and CSV headers exist."""
    html = INDEX_HTML.read_text(encoding="utf-8")

    # Screener filter dropdown & options
    assert 'id="chipAccumFilter"' in html
    for val in ("all", "mf_pos", "mf_streak3", "whale_up", "resonance"):
        assert f'value="{val}"' in html

    # 3 new strategy buttons
    for strat in ("smartMoneyResonance", "mainForceAccum", "whaleAccum"):
        assert f'data-strategy="{strat}"' in html

    # 2 new sortable columns
    assert 'data-sort="mainForce5dLots"' in html
    assert 'data-sort="whale400CumDiffPp"' in html

    # Drawer chip accumulation panel
    assert 'id="drChipAccumSection"' in html
    assert 'id="drChipAccumContainer"' in html
    assert 'id="drChipAccumStatusBadge"' in html

    # Header status badges
    assert 'id="chipAccumEndpointBadge"' in html
    assert 'id="tdccEndpointBadge"' in html

    # CSV export headers
    for col in (
        "主力5日累買(張)",
        "主力連買天數",
        "主力5日集中度(%)",
        "大戶400張持股(%)",
        "大戶累積增減(pp)",
        "大戶累積買進(張)",
    ):
        assert col in html


def test_render_screener_score_mode_badge_all_8_combinations() -> None:
    """Verify #scoreModeBadge accurately reflects all 8 (hasT86, hasMainForce, hasTdcc) combinations."""
    cases = [
        (True, True, True, "滿分100（主力累買＋大戶集保）"),
        (False, True, True, "滿分100（主力累買＋大戶集保，無單日T86）"),
        (True, True, False, "滿分100（主力累買＋法人動能，待載入TDCC）"),
        (False, True, False, "滿分100（主力累買，無單日T86/TDCC）"),
        (True, False, True, "滿分100（大戶集保＋法人動能，待載入主力累買）"),
        (False, False, True, "滿分100（大戶集保，無單日T86/主力累買）"),
        (True, False, False, "滿分100（單日T86＋價量估值，無多日籌碼）"),
        (False, False, False, "滿分100（價量流動與估值，無籌碼資料）"),
    ]

    out = _run_node_js(
        ["renderScreener"],
        """
        const makeEl = () => ({
          textContent: '',
          innerHTML: '',
          classList: { add() {}, remove() {} },
        });
        const els = {};
        const document = {
          getElementById: (id) => (els[id] ||= makeEl()),
          querySelectorAll: () => [],
        };
        const getFilteredStocks = () => [];
        const results = {};
        for (const [hasT86, hasMainForce, hasTdcc] of input.combos) {
          globalThis.state = {
            stocks: [{ code: '2330' }],
            t86Map: hasT86 ? new Map([['2330', {}]]) : new Map(),
            chipAccumMap: hasMainForce ? new Map([['2330', {}]]) : new Map(),
            tdccMap: hasTdcc ? new Map([['2330', {}]]) : new Map(),
            screener: { sortField: 'score', sortDir: 'desc', page: 1, pageSize: 20 },
          };
          renderScreener();
          results[`${hasT86},${hasMainForce},${hasTdcc}`] = els.scoreModeBadge.textContent;
        }
        // Also verify empty-stocks state
        globalThis.state = {
          stocks: [],
          t86Map: new Map(),
          chipAccumMap: new Map(),
          tdccMap: new Map(),
          screener: { sortField: 'score', sortDir: 'desc', page: 1, pageSize: 20 },
        };
        renderScreener();
        results.empty = els.scoreModeBadge.textContent;
        process.stdout.write(JSON.stringify(results));
        """,
        {"combos": [[t, m, d] for t, m, d, _ in cases]},
    )

    assert out["empty"] == "評分權重：尚未載入"
    for has_t86, has_mf, has_tdcc, expected in cases:
        key = f"{str(has_t86).lower()},{str(has_mf).lower()},{str(has_tdcc).lower()}"
        assert out[key] == expected, f"Mismatch for {key}: got {out[key]!r}"

    # Explicit regression check for Challenger 2 Bug #1: (false, true, true)
    no_t86_both = out["false,true,true"]
    assert "主力累買" in no_t86_both
    assert "大戶集保" in no_t86_both
    assert "無籌碼資料" not in no_t86_both


def test_export_screener_csv_rfc4180_formula_safety_and_sparse_undefined() -> None:
    """Verify exportScreenerCsv escapes quotes, neutralizes formulas, and handles undefined/NaN fields."""
    quoted_stock = _base_stock(code="2317", name='鴻海 "Foxconn"', score=82)
    formula_eq = _base_stock(code="2454", name="=CMD|' /C calc'!A0", score=75)
    formula_plus = _base_stock(code="3008", name="+SUM(1,2)", score=70)
    # Sparse stock missing optional chip & numeric fields (will become undefined in JS)
    sparse_stock = {"code": "9958", "name": "世紀鋼"}

    out = _run_node_js(
        ["exportScreenerCsv"],
        """
        const rows = input.rows.map((r) => ({ ...r }));
        // Inject NaN on sparse stock to ensure Number.isFinite guards NaN as well as undefined
        rows[3].mainForce5dLots = Number.NaN;
        rows[3].whale400CumDiffPp = Number.NaN;
        let capturedCsv = '';
        let toastMsg = '';
        const getFilteredStocks = () => rows;
        const showToast = (msg) => { toastMsg = msg; };
        const getTaipeiTodayYmd = () => '20261224';
        const state = { tradeDateYmd: '20261224' };
        class FakeBlob {
          constructor(parts) { capturedCsv = parts.join(''); }
        }
        const Blob = FakeBlob;
        const URL = { createObjectURL: () => 'blob:fake', revokeObjectURL: () => {} };
        const document = {
          createElement: () => ({ click() {}, href: '', download: '' }),
          body: { appendChild() {}, removeChild() {} },
        };
        exportScreenerCsv();
        process.stdout.write(JSON.stringify({ csv: capturedCsv, toast: toastMsg }));
        """,
        {"rows": [quoted_stock, formula_eq, formula_plus, sparse_stock]},
    )

    raw_csv = out["csv"]
    assert raw_csv.startswith("\ufeff")
    parsed = list(csv.reader(io.StringIO(raw_csv.lstrip("\ufeff"))))
    assert len(parsed) == 5  # header + 4 rows
    header_len = len(parsed[0])
    assert header_len == 19
    for row in parsed[1:]:
        assert len(row) == header_len

    # Row 1: double quotes round-trip cleanly via RFC-4180 csv.reader
    assert parsed[1][0] == "2317"
    assert parsed[1][1] == '鴻海 "Foxconn"'

    # Row 2 & 3: CSV formula injection neutralized with leading apostrophe
    assert parsed[2][0] == "2454"
    assert parsed[2][1] == "'=CMD|' /C calc'!A0"
    assert parsed[3][0] == "3008"
    assert parsed[3][1] == "'+SUM(1,2)"

    # Row 4: sparse stock with undefined & NaN exports empty numeric cells without TypeError
    assert parsed[4][0] == "9958"
    assert parsed[4][1] == "世紀鋼"
    assert all(cell == "" for cell in parsed[4][2:])


def test_is_common_stock_code_excludes_91xx_tdr_and_nan_filter_guard() -> None:
    """Verify isCommonStockCode excludes 91xx TDRs and getFilteredStocks rejects NaN chip values."""
    out = _run_node_js(
        ["isCommonStockCode", "getFilteredStocks"],
        """
        const codes = ['2330', '0050', '9103', '9188', '911608', '9958'];
        const commonFlags = Object.fromEntries(codes.map((c) => [c, isCommonStockCode(c)]));

        const state = {
          stocks: [
            { ...input.base, code: '2330', mainForce5dLots: 1500, whale400CumDiffPp: 1.2 },
            { ...input.base, code: '9103', mainForce5dLots: 1500, whale400CumDiffPp: 1.2 },
            { ...input.base, code: '2317', mainForce5dLots: Number.NaN, whale400CumDiffPp: 1.2 },
          ],
          screener: {
            commonOnly: true,
            strategy: 'all',
            search: '',
            minVolumeLots: 0,
            minYield: 0,
            chipAccumFilter: 'mf_pos',
            sortField: 'mainForce5dLots',
            sortDir: 'desc',
          },
        };
        const mfPosCodes = getFilteredStocks().map((s) => s.code);
        process.stdout.write(JSON.stringify({ commonFlags, mfPosCodes }));
        """,
        {"base": _base_stock()},
    )

    assert out["commonFlags"]["2330"] is True
    assert out["commonFlags"]["9958"] is True
    assert out["commonFlags"]["0050"] is False
    assert out["commonFlags"]["9103"] is False
    assert out["commonFlags"]["9188"] is False
    assert out["commonFlags"]["911608"] is False
    # 9103 excluded by commonOnly; 2317 excluded because mainForce5dLots is NaN
    assert out["mfPosCodes"] == ["2330"]

