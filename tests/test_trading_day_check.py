"""Unit, CLI, and Node.js worker tests for TWSE trading-day gate (twse-pulse)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_twse_trading_day as checker  # noqa: E402

SAMPLE_RWD_ZH_2026 = {
    "stat": "ok",
    "title": "115 年市場開休市日期",
    "fields": ["日期", "名稱", "說明"],
    "data": [
        ["2026-01-01", "中華民國開國紀念日", "依規定放假1日。"],
        ["2026-01-02", "國曆新年開始交易日", "國曆新年開始交易。"],
        ["2026-02-11", "農曆春節前最後交易日", "農曆春節前最後交易。\r\n"],
        ["2026-02-12", "市場無交易，僅辦理結算交割作業", ""],
        ["2026-02-13", "市場無交易，僅辦理結算交割作業", ""],
        ["2026-02-23", "農曆春節後開始交易日", "農曆春節後開始交易。"],
        ["2026-12-25", "行憲紀念日", "依規定放假1日。"],
    ],
}

SAMPLE_RWD_ZH_2027 = {
    "stat": "ok",
    "title": "116 年市場開休市日期",
    "fields": ["日期", "名稱", "說明"],
    "data": [
        [
            "2027-02-01",
            "農曆春節前最後交易日",
            "農曆春節前最後交易。\r\n2月2日及2月3日市場無交易，僅辦理結算交割作業。\r\n",
        ],
        ["2027-02-02", "市場無交易，僅辦理結算交割作業。", ""],
        ["2027-02-03", "市場無交易，僅辦理結算交割作業。", ""],
    ],
}


# ---------------------------------------------------------------------------
# 1. Python checker tests
# ---------------------------------------------------------------------------


def test_is_twse_closure_row_all_cases():
    assert checker.is_twse_closure_row("國曆新年開始交易日", "國曆新年開始交易。") is False
    assert checker.is_twse_closure_row("農曆春節後開始交易日", "農曆春節後開始交易。") is False
    assert (
        checker.is_twse_closure_row(
            "農曆春節前最後交易日",
            "農曆春節前最後交易。\r\n2月2日及2月3日市場無交易，僅辦理結算交割作業。\r\n",
        )
        is False
    )
    assert (
        checker.is_twse_closure_row(
            "農曆春節前最後交易日",
            "2月8日市場無交易，僅辦理結算交割作業。",
        )
        is True
    )
    assert checker.is_twse_closure_row("市場無交易，僅辦理結算交割作業", "") is True
    assert checker.is_twse_closure_row("行憲紀念日", "依規定放假1日。") is True


def test_python_checker_live_and_fallback_and_override(monkeypatch, capsys):
    def fake_fetcher(url: str, timeout: float):
        if "rwd/zh" in url and "date=20260101" in url:
            return SAMPLE_RWD_ZH_2026
        if "rwd/zh" in url and "date=20270101" in url:
            return SAMPLE_RWD_ZH_2027
        raise RuntimeError("unexpected url")

    assert checker.check_twse_trading_day("2026-12-26", fetcher=fake_fetcher)["is_trading_day"] is False
    assert checker.check_twse_trading_day("2026-12-25", fetcher=fake_fetcher)["is_trading_day"] is False
    assert checker.check_twse_trading_day("2026-12-24", fetcher=fake_fetcher)["is_trading_day"] is True
    assert checker.check_twse_trading_day("2026-01-02", fetcher=fake_fetcher)["is_trading_day"] is True
    assert checker.check_twse_trading_day("2026-02-12", fetcher=fake_fetcher)["is_trading_day"] is False
    assert checker.check_twse_trading_day("2027-02-01", fetcher=fake_fetcher)["is_trading_day"] is True
    assert checker.check_twse_trading_day("2027-02-02", fetcher=fake_fetcher)["is_trading_day"] is False

    # Fallback chain: EN -> CDN -> static -> fail-open
    def always_fail(url: str, timeout: float):
        raise OSError("down")

    static_res = checker.check_twse_trading_day("2026-12-25", fetcher=always_fail)
    assert static_res["is_trading_day"] is False
    assert static_res["source"] == "static_fallback"

    fail_open_res = checker.check_twse_trading_day("2030-05-15", fetcher=always_fail)
    assert fail_open_res["is_trading_day"] is True
    assert fail_open_res["source"] == "fallback_fail_open"
    assert "fail-open" in capsys.readouterr().err

    # Env override
    monkeypatch.setenv("TWSE_EXTRA_CLOSED_DATES", "2026-07-24")
    ov_res = checker.check_twse_trading_day("2026-07-24", fetcher=fake_fetcher)
    assert ov_res["is_trading_day"] is False
    assert ov_res["source"] == "env_override"


def test_cli_github_output(tmp_path: Path, monkeypatch, capsys):
    gh_out = tmp_path / "gh_output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_out))
    monkeypatch.setattr(
        checker,
        "_default_fetch_json",
        lambda url, timeout=10.0, retries=2: SAMPLE_RWD_ZH_2026,
    )

    rc = checker.main(["--date", "2026-12-25", "--github-output"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["is_trading_day"] is False
    kv = dict(line.split("=", 1) for line in gh_out.read_text(encoding="utf-8").splitlines())
    assert kv["is_trading_day"] == "false"
    assert kv["should_run"] == "false"
    assert kv["target_date"] == "2026-12-25"
    assert kv["source"] == "twse_rwd_zh"


DGPA_FIXTURE_1_NORMAL = """<HTML lang="zh-TW"><HEAD><META http-equiv=Content-Type content="text/html; charset=UTF-8"></HEAD><BODY>
<div class="Header_Div"><div class="Header_YMD">115年 12月 28日 天然災害停止上班及上課情形</div></div>
<div id="Content">
  <div class="f_right Content_Updata"><h4 style="font-weight:normal">更新時間：2026/12/28 07:30:05</h4></div>
  <TABLE id="Table" rules="ALL">
    <TR class="Table_Head"><TH>縣市名稱</TH><TH>是否停止上班上課情形</TH></TR>
    <TBODY class="Table_Body">
      <TR><TD headers='city_Name' vAlign=center align=left width='100%' colspan='2'><FONT color=#000000 ><h2>無停班停課訊息。</h2><br></FONT></TD></TR>
    </TBODY>
  </TABLE>
</div></BODY></HTML>"""

DGPA_FIXTURE_2_FULLDAY = """<HTML lang="zh-TW"><HEAD><META http-equiv=Content-Type content="text/html; charset=UTF-8"></HEAD><BODY>
<div class="Header_Div"><div class="Header_YMD">115年 07月 24日 天然災害停止上班及上課情形</div></div>
<div id="Content">
  <div class="f_right Content_Updata"><h4 style="font-weight:normal">更新時間：2026/07/24 06:15:10</h4></div>
  <TABLE id="Table" rules="ALL">
    <TR class="Table_Head"><TH>縣市名稱</TH><TH>是否停止上班上課情形</TH></TR>
    <TBODY class="Table_Body">
      <TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >基隆市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#FF0000 >今天停止上班、停止上課。  </FONT></TD></TR><TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >臺北市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#FF0000 >今天停止上班、停止上課。  </FONT></TD></TR>
    </TBODY>
  </TABLE>
</div></BODY></HTML>"""

DGPA_FIXTURE_3_MORNING = """<HTML lang="zh-TW"><HEAD><META http-equiv=Content-Type content="text/html; charset=UTF-8"></HEAD><BODY>
<div class="Header_Div"><div class="Header_YMD">115年 07月 24日 天然災害停止上班及上課情形</div></div>
<div id="Content">
  <div class="f_right Content_Updata"><h4 style="font-weight:normal">更新時間：2026/07/24 05:00:00</h4></div>
  <TABLE id="Table" rules="ALL"><TBODY class="Table_Body">
    <TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >臺北市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#FF0000 >今天上午停止上班、停止上課。  </FONT></TD></TR>
  </TBODY></TABLE>
</div></BODY></HTML>"""

DGPA_FIXTURE_4_SCHOOL_ONLY = """<HTML lang="zh-TW"><HEAD><META http-equiv=Content-Type content="text/html; charset=UTF-8"></HEAD><BODY>
<div class="Header_Div"><div class="Header_YMD">115年 07月 24日 天然災害停止上班及上課情形</div></div>
<div id="Content">
  <div class="f_right Content_Updata"><h4 style="font-weight:normal">更新時間：2026/07/24 06:30:00</h4></div>
  <TABLE id="Table" rules="ALL"><TBODY class="Table_Body">
    <TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >臺北市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#FF0000 >今天照常上班、停止上課。  </FONT></TD></TR>
  </TBODY></TABLE>
</div></BODY></HTML>"""

DGPA_FIXTURE_5_TOMORROW = """<HTML lang="zh-TW"><HEAD><META http-equiv=Content-Type content="text/html; charset=UTF-8"></HEAD><BODY>
<div class="Header_Div"><div class="Header_YMD">115年 07月 23日 天然災害停止上班及上課情形</div></div>
<div id="Content">
  <div class="f_right Content_Updata"><h4 style="font-weight:normal">更新時間：2026/07/23 20:31:11</h4></div>
  <TABLE id="Table" rules="ALL"><TBODY class="Table_Body">
    <TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >臺北市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#000000 >尚未列入警戒區。  </FONT><br><FONT color=#FF0000 >明天停止上班、停止上課。  </FONT></TD></TR>
  </TBODY></TABLE>
</div></BODY></HTML>"""

DGPA_FIXTURE_6_EVENING = """<HTML lang="zh-TW"><HEAD><META http-equiv=Content-Type content="text/html; charset=UTF-8"></HEAD><BODY>
<div class="Header_Div"><div class="Header_YMD">115年 07月 24日 天然災害停止上班及上課情形</div></div>
<div id="Content">
  <div class="f_right Content_Updata"><h4 style="font-weight:normal">更新時間：2026/07/24 10:35:00</h4></div>
  <TABLE id="Table" rules="ALL"><TBODY class="Table_Body">
    <TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >臺北市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#FF0000 >今天晚上06:00起停止上班、停止上課。  </FONT></TD></TR>
  </TBODY></TABLE>
</div></BODY></HTML>"""

DGPA_FIXTURE_7_OTHER_COUNTY = """<HTML lang="zh-TW"><HEAD><META http-equiv=Content-Type content="text/html; charset=UTF-8"></HEAD><BODY>
<div class="Header_Div"><div class="Header_YMD">115年 07月 24日 天然災害停止上班及上課情形</div></div>
<div id="Content">
  <div class="f_right Content_Updata"><h4 style="font-weight:normal">更新時間：2026/07/24 07:00:00</h4></div>
  <TABLE id="Table" rules="ALL"><TBODY class="Table_Body">
    <TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >臺北市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#000080 >今天照常上班、照常上課。  </FONT></TD></TR><TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >新北市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#FF0000 >今天停止上班、停止上課。  </FONT></TD></TR><TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >高雄市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#FF0000 >今天停止上班、停止上課。  </FONT></TD></TR>
  </TBODY></TABLE>
</div></BODY></HTML>"""

DGPA_FIXTURE_8_SUBAREA = """<HTML lang="zh-TW"><HEAD><META http-equiv=Content-Type content="text/html; charset=UTF-8"></HEAD><BODY>
<div class="Header_Div"><div class="Header_YMD">115年 10月 25日 天然災害停止上班及上課情形</div></div>
<div id="Content">
  <div class="f_right Content_Updata"><h4 style="font-weight:normal">更新時間：2026/10/25 06:45:00</h4></div>
  <TABLE id="Table" rules="ALL"><TBODY class="Table_Body">
    <TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >臺北市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#000080 >今天照常上班、照常上課。  </FONT><br><FONT color=#FF0000 >陽明山國小:今天停止上班、停止上課。  </FONT></TD></TR>
  </TBODY></TABLE>
</div></BODY></HTML>"""

DGPA_FIXTURE_9_STALE = """<HTML lang="zh-TW"><HEAD><META http-equiv=Content-Type content="text/html; charset=UTF-8"></HEAD><BODY>
<div class="Header_Div"><div class="Header_YMD">115年 07月 20日 天然災害停止上班及上課情形</div></div>
<div id="Content">
  <div class="f_right Content_Updata"><h4 style="font-weight:normal">更新時間：2026/07/20 20:00:00</h4></div>
  <TABLE id="Table" rules="ALL"><TBODY class="Table_Body">
    <TR><TD headers='city_Name' vAlign=center align=middle width='13%'><FONT >臺北市</FONT></TD><TD headers='StopWorkSchool_Info' vAlign=center align=left width='70%'><FONT color=#FF0000 >今天停止上班、停止上課。  </FONT></TD></TR>
  </TBODY></TABLE>
</div></BODY></HTML>"""


@pytest.mark.parametrize(
    ("html_doc", "target_date", "expected_closed"),
    [
        (DGPA_FIXTURE_1_NORMAL, "2026-12-28", False),
        (DGPA_FIXTURE_2_FULLDAY, "2026-07-24", True),
        (DGPA_FIXTURE_3_MORNING, "2026-07-24", True),
        (DGPA_FIXTURE_4_SCHOOL_ONLY, "2026-07-24", False),
        (DGPA_FIXTURE_5_TOMORROW, "2026-07-23", False),
        (DGPA_FIXTURE_5_TOMORROW, "2026-07-24", True),
        (DGPA_FIXTURE_6_EVENING, "2026-07-24", False),
        (DGPA_FIXTURE_7_OTHER_COUNTY, "2026-07-24", False),
        (DGPA_FIXTURE_8_SUBAREA, "2026-10-25", False),
        (DGPA_FIXTURE_9_STALE, "2026-07-24", False),
    ],
)
def test_python_dgpa_all_nine_fixtures(html_doc: str, target_date: str, expected_closed: bool):
    parsed = checker.parse_dgpa_taipei_work_suspension(html_doc, target_date)
    assert parsed["ok"] is True
    assert parsed["is_closed"] is expected_closed


def test_python_dgpa_integration_precedence_and_fail_open(monkeypatch, capsys):
    twse_fetcher = lambda url, timeout: SAMPLE_RWD_ZH_2026

    res_typhoon = checker.check_twse_trading_day(
        "2026-07-24",
        fetcher=twse_fetcher,
        dgpa_fetcher=lambda url, timeout: DGPA_FIXTURE_2_FULLDAY,
    )
    assert res_typhoon["is_trading_day"] is False
    assert res_typhoon["source"] == "dgpa_nds"
    assert res_typhoon["holiday_name"] == "天然災害停止上班（臺北市）"

    def forbid_dgpa(url: str, timeout: float) -> str:
        raise AssertionError("DGPA must not be fetched when already closed")

    assert checker.check_twse_trading_day("2026-12-25", fetcher=twse_fetcher, dgpa_fetcher=forbid_dgpa)["source"] == "twse_rwd_zh"
    assert checker.check_twse_trading_day("2026-12-26", fetcher=twse_fetcher, dgpa_fetcher=forbid_dgpa)["source"] == "weekday_rule"

    capsys.readouterr()
    res_fail_open = checker.check_twse_trading_day(
        "2026-07-24",
        fetcher=twse_fetcher,
        dgpa_fetcher=lambda url, timeout: (_ for _ in ()).throw(TimeoutError("DGPA timeout")),
    )
    assert res_fail_open["is_trading_day"] is True
    assert res_fail_open["source"] == "twse_rwd_zh"
    assert "fail-open" in capsys.readouterr().err

    # Live-fetch date-window guard
    live_calls = {"n": 0}
    monkeypatch.setattr(
        checker,
        "_default_fetch_text",
        lambda url, timeout=10.0, retries=1: (live_calls.__setitem__("n", live_calls["n"] + 1) or DGPA_FIXTURE_2_FULLDAY),
    )
    checker.check_twse_trading_day("2026-07-22", fetcher=twse_fetcher, today="2026-07-24")
    assert live_calls["n"] == 0
    res_live = checker.check_twse_trading_day("2026-07-24", fetcher=twse_fetcher, today="2026-07-24")
    assert res_live["is_trading_day"] is False
    assert res_live["source"] == "dgpa_nds"
    assert live_calls["n"] == 1


# ---------------------------------------------------------------------------
# 2. Node.js subprocess tests for cloudflare-cron-dispatcher/worker.js
# ---------------------------------------------------------------------------


def test_cloudflare_worker_trading_day_logic_via_node():
    worker_path = (REPO_ROOT / "cloudflare-cron-dispatcher" / "worker.js").resolve()
    assert worker_path.exists()

    js_script = f"""
import assert from 'node:assert/strict';
import {{ pathToFileURL }} from 'node:url';

const mod = await import(pathToFileURL({json.dumps(str(worker_path))}).href);
const {{
  isTwseClosureRow,
  getTaipeiDateInfo,
  checkTwseTradingDay,
  shouldCheckTradingDayForCron,
  handleScheduled,
}} = mod;

// 1. Row classification edge cases
assert.equal(isTwseClosureRow('國曆新年開始交易日', '國曆新年開始交易。'), false);
assert.equal(isTwseClosureRow('農曆春節後開始交易日', '農曆春節後開始交易。'), false);
assert.equal(
  isTwseClosureRow(
    '農曆春節前最後交易日',
    '農曆春節前最後交易。\\r\\n2月2日及2月3日市場無交易，僅辦理結算交割作業。\\r\\n'
  ),
  false
);
assert.equal(
  isTwseClosureRow('農曆春節前最後交易日', '2月8日市場無交易，僅辦理結算交割作業。'),
  true
);
assert.equal(isTwseClosureRow('市場無交易，僅辦理結算交割作業', ''), true);
assert.equal(isTwseClosureRow('行憲紀念日', '依規定放假1日。'), true);

// 2. UTC -> Asia/Taipei date rollover (2026-12-24 23:41 UTC = 2026-12-25 07:41 TST)
const tpPre = getTaipeiDateInfo(new Date('2026-12-24T23:41:00Z'));
assert.equal(tpPre.dateStr, '2026-12-25');
assert.equal(tpPre.isWeekend, false);

// 3. Weekend check never hits network
const satRes = await checkTwseTradingDay({{
  now: new Date('2026-12-26T02:00:00Z'),
  fetchImpl: async () => {{ throw new Error('should not fetch on weekend'); }},
}});
assert.equal(satRes.isTradingDay, false);
assert.equal(satRes.source, 'weekday_rule');

// 4. Extra closed dates env override
const typhoonRes = await checkTwseTradingDay({{
  now: new Date('2026-07-23T23:41:00Z'), // 2026-07-24 07:41 TST
  env: {{ TWSE_EXTRA_CLOSED_DATES: '2026-07-24' }},
  fetchImpl: async () => {{ throw new Error('should not fetch on env override'); }},
}});
assert.equal(typhoonRes.isTradingDay, false);
assert.equal(typhoonRes.source, 'env_override');

// 5. Mocked TWSE RWD ZH + DGPA normal day payload for 2026 & 2027
const DGPA_FIXTURE_1_NORMAL = {json.dumps(DGPA_FIXTURE_1_NORMAL)};
const DGPA_FIXTURE_2_FULLDAY = {json.dumps(DGPA_FIXTURE_2_FULLDAY)};
const DGPA_FIXTURE_3_MORNING = {json.dumps(DGPA_FIXTURE_3_MORNING)};
const DGPA_FIXTURE_4_SCHOOL_ONLY = {json.dumps(DGPA_FIXTURE_4_SCHOOL_ONLY)};
const DGPA_FIXTURE_5_TOMORROW = {json.dumps(DGPA_FIXTURE_5_TOMORROW)};
const DGPA_FIXTURE_6_EVENING = {json.dumps(DGPA_FIXTURE_6_EVENING)};
const DGPA_FIXTURE_7_OTHER_COUNTY = {json.dumps(DGPA_FIXTURE_7_OTHER_COUNTY)};
const DGPA_FIXTURE_8_SUBAREA = {json.dumps(DGPA_FIXTURE_8_SUBAREA)};
const DGPA_FIXTURE_9_STALE = {json.dumps(DGPA_FIXTURE_9_STALE)};

const makeHtmlResp = (htmlText) => ({{
  ok: true,
  status: 200,
  arrayBuffer: async () => new TextEncoder().encode(htmlText).buffer,
}});

const mockTwseFetch = async (url) => {{
  if (url.includes('date=20260101')) {{
    return {{
      ok: true,
      status: 200,
      json: async () => ({json.dumps(SAMPLE_RWD_ZH_2026)}),
    }};
  }}
  if (url.includes('date=20270101')) {{
    return {{
      ok: true,
      status: 200,
      json: async () => ({json.dumps(SAMPLE_RWD_ZH_2027)}),
    }};
  }}
  if (url.includes('dgpa.gov.tw')) {{
    return makeHtmlResp(DGPA_FIXTURE_1_NORMAL);
  }}
  throw new Error('Unexpected URL: ' + url);
}};

const hol2026 = await checkTwseTradingDay({{
  now: new Date('2026-12-24T23:41:00Z'), // 2026-12-25 TST
  fetchImpl: mockTwseFetch,
}});
assert.equal(hol2026.isTradingDay, false);
assert.equal(hol2026.source, 'twse_rwd_zh');

const openMilestone = await checkTwseTradingDay({{
  now: new Date('2026-01-01T23:41:00Z'), // 2026-01-02 TST
  fetchImpl: mockTwseFetch,
}});
assert.equal(openMilestone.isTradingDay, true);

const settleOnly = await checkTwseTradingDay({{
  now: new Date('2026-02-11T23:41:00Z'), // 2026-02-12 TST
  fetchImpl: mockTwseFetch,
}});
assert.equal(settleOnly.isTradingDay, false);

const trap2027 = await checkTwseTradingDay({{
  now: new Date('2027-01-31T23:41:00Z'), // 2027-02-01 TST
  fetchImpl: mockTwseFetch,
}});
assert.equal(trap2027.isTradingDay, true);

// 6. Fail-open on network error
const failOpen = await checkTwseTradingDay({{
  now: new Date('2026-12-23T23:41:00Z'), // 2026-12-24 TST
  fetchImpl: async () => {{ throw new Error('network timeout'); }},
}});
assert.equal(failOpen.isTradingDay, true);
assert.equal(failOpen.source, 'fallback_fail_open');

// 7. Cron gating & 35 21 * * FRI exemption
assert.equal(shouldCheckTradingDayForCron('41 23 * * SUN-THU'), true);
assert.equal(shouldCheckTradingDayForCron('41 9 * * MON-FRI'), true);
assert.equal(shouldCheckTradingDayForCron('48 23 * * SUN-THU'), true);
assert.equal(shouldCheckTradingDayForCron('48 9 * * MON-FRI'), true);
assert.equal(shouldCheckTradingDayForCron('35 21 * * FRI'), false);

// Daily cron on 2026-12-25 holiday -> skipped, zero GitHub dispatch calls
let dispatchCalls = 0;
const skippedDaily = await handleScheduled(
  {{ cron: '41 23 * * SUN-THU' }},
  {{ GITHUB_PAT: 'test-token' }},
  {{
    now: new Date('2026-12-24T23:41:00Z'),
    fetchImpl: async (url, opts) => {{
      if (url.includes('api.github.com')) {{
        dispatchCalls += 1;
        return {{ ok: true, status: 204, text: async () => '' }};
      }}
      return mockTwseFetch(url, opts);
    }},
  }}
);
assert.equal(skippedDaily.skipped, true);
assert.equal(dispatchCalls, 0);

// Weekly cron (35 21 * * FRI = Sat 05:35 TST) -> NEVER blocked by weekend/today/DGPA check
const weeklyRun = await handleScheduled(
  {{ cron: '35 21 * * FRI' }},
  {{ GITHUB_PAT: 'test-token' }},
  {{
    now: new Date('2026-12-25T21:35:00Z'), // Sat 2026-12-26 05:35 TST
    fetchImpl: async (url) => {{
      if (url.includes('twse.com.tw') || url.includes('dgpa.gov.tw')) {{
        throw new Error('weekly cron must not check today trading day or DGPA');
      }}
      if (url.includes('api.github.com')) {{
        dispatchCalls += 1;
        return {{ ok: true, status: 204, text: async () => '' }};
      }}
      throw new Error('Unexpected URL: ' + url);
    }},
  }}
);
assert.equal(weeklyRun.skipped, false);
assert.equal(dispatchCalls, 1);
assert.equal(weeklyRun.dispatched[0].workflow, 'weekly-review.yml');

// 8. Regression: default.scheduled & handleScheduled honor controller.scheduledTime
const workerDefault = mod.default;
const origFetch = globalThis.fetch;
try {{
  let ghCalls = [];
  globalThis.fetch = async (url, opts) => {{
    if (String(url).includes('api.github.com')) {{
      ghCalls.push(String(url));
      return new Response(null, {{ status: 204 }});
    }}
    return mockTwseFetch(String(url), opts);
  }};

  // 8a. default.scheduled on open trading day (2026-12-23T23:41:00Z -> 2026-12-24 07:41 TST)
  let pending;
  await workerDefault.scheduled(
    {{ cron: '41 23 * * SUN-THU', scheduledTime: Date.parse('2026-12-23T23:41:00Z') }},
    {{ GITHUB_PAT: 'test-token' }},
    {{ waitUntil: (p) => {{ pending = p; }} }}
  );
  const openViaDefault = await pending;
  assert.equal(openViaDefault.skipped, false);
  assert.equal(ghCalls.length, 1);

  // 8b. default.scheduled on closed holiday (2026-12-24T23:41:00Z -> 2026-12-25 07:41 TST)
  ghCalls = [];
  await workerDefault.scheduled(
    {{ cron: '41 23 * * SUN-THU', scheduledTime: Date.parse('2026-12-24T23:41:00Z') }},
    {{ GITHUB_PAT: 'test-token' }},
    {{ waitUntil: (p) => {{ pending = p; }} }}
  );
  const closedViaDefault = await pending;
  assert.equal(closedViaDefault.skipped, true);
  assert.equal(closedViaDefault.check.targetDate, '2026-12-25');
  assert.equal(ghCalls.length, 0);

  // 8c. handleScheduled directly with controller.scheduledTime (open trading day)
  ghCalls = [];
  const openViaHandle = await handleScheduled(
    {{ cron: '41 23 * * SUN-THU', scheduledTime: Date.parse('2026-12-23T23:41:00Z') }},
    {{ GITHUB_PAT: 'test-token' }}
  );
  assert.equal(openViaHandle.skipped, false);
  assert.equal(ghCalls.length, 1);

  // 8d. handleScheduled directly with controller.scheduledTime (closed holiday)
  ghCalls = [];
  const closedViaHandle = await handleScheduled(
    {{ cron: '41 23 * * SUN-THU', scheduledTime: Date.parse('2026-12-24T23:41:00Z') }},
    {{ GITHUB_PAT: 'test-token' }}
  );
  assert.equal(closedViaHandle.skipped, true);
  assert.equal(closedViaHandle.check.targetDate, '2026-12-25');
  assert.equal(ghCalls.length, 0);

  // 8e. Defensive fallback when controller.scheduledTime is invalid/NaN
  ghCalls = [];
  const invalidScheduledRes = await handleScheduled(
    {{ cron: '41 23 * * SUN-THU', scheduledTime: Number.NaN }},
    {{ GITHUB_PAT: 'test-token' }}
  );
  assert.equal(typeof invalidScheduledRes.skipped, 'boolean');
}} finally {{
  globalThis.fetch = origFetch;
}}

// 9. DGPA natural disaster parsing (all 9 fixtures) & Worker integration
const {{ DGPA_NDS_URL, parseDgpaTaipeiWorkSuspension }} = mod;
assert.equal(DGPA_NDS_URL, 'https://www.dgpa.gov.tw/typh/daily/nds.html');

const fixtureCases = [
  [DGPA_FIXTURE_1_NORMAL, '2026-12-28', false],
  [DGPA_FIXTURE_2_FULLDAY, '2026-07-24', true],
  [DGPA_FIXTURE_3_MORNING, '2026-07-24', true],
  [DGPA_FIXTURE_4_SCHOOL_ONLY, '2026-07-24', false],
  [DGPA_FIXTURE_5_TOMORROW, '2026-07-23', false],
  [DGPA_FIXTURE_5_TOMORROW, '2026-07-24', true],
  [DGPA_FIXTURE_6_EVENING, '2026-07-24', false],
  [DGPA_FIXTURE_7_OTHER_COUNTY, '2026-07-24', false],
  [DGPA_FIXTURE_8_SUBAREA, '2026-10-25', false],
  [DGPA_FIXTURE_9_STALE, '2026-07-24', false],
];
for (const [doc, dtStr, expectedClosed] of fixtureCases) {{
  const parsed = parseDgpaTaipeiWorkSuspension(doc, dtStr);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.isClosed, expectedClosed);
}}

// 9a. Taipei full-day typhoon closes an open weekday in checkTwseTradingDay & handleScheduled
let dgpaDispatchCalls = 0;
const typhoonFetch = async (url) => {{
  if (url.includes('twse.com.tw')) {{
    return {{ ok: true, status: 200, json: async () => ({json.dumps(SAMPLE_RWD_ZH_2026)}) }};
  }}
  if (url.includes('dgpa.gov.tw')) {{
    return makeHtmlResp(DGPA_FIXTURE_2_FULLDAY);
  }}
  if (url.includes('api.github.com')) {{
    dgpaDispatchCalls += 1;
    return {{ ok: true, status: 204, text: async () => '' }};
  }}
  throw new Error('Unexpected URL: ' + url);
}};

const dgpaClosed = await checkTwseTradingDay({{
  now: new Date('2026-07-23T23:41:00Z'), // 2026-07-24 07:41 TST
  fetchImpl: typhoonFetch,
}});
assert.equal(dgpaClosed.isTradingDay, false);
assert.equal(dgpaClosed.source, 'dgpa_nds');
assert.equal(dgpaClosed.holidayName, '天然災害停止上班（臺北市）');

const skippedTyphoon = await handleScheduled(
  {{ cron: '41 23 * * SUN-THU' }},
  {{ GITHUB_PAT: 'test-token' }},
  {{ now: new Date('2026-07-23T23:41:00Z'), fetchImpl: typhoonFetch }}
);
assert.equal(skippedTyphoon.skipped, true);
assert.equal(skippedTyphoon.check.source, 'dgpa_nds');
assert.equal(dgpaDispatchCalls, 0);

// 9b. TWSE_ENABLE_DGPA_CHECK=false disables DGPA fetch
const dgpaDisabled = await checkTwseTradingDay({{
  now: new Date('2026-07-23T23:41:00Z'),
  env: {{ TWSE_ENABLE_DGPA_CHECK: 'false' }},
  fetchImpl: async (url) => {{
    if (url.includes('dgpa.gov.tw')) throw new Error('DGPA should be disabled');
    return mockTwseFetch(url);
  }},
}});
assert.equal(dgpaDisabled.isTradingDay, true);
assert.equal(dgpaDisabled.source, 'twse_rwd_zh');

// 9c. DGPA still closes even when TWSE RWD ZH fails open
const dgpaWhenTwseDown = await checkTwseTradingDay({{
  now: new Date('2026-07-23T23:41:00Z'),
  fetchImpl: async (url) => {{
    if (url.includes('twse.com.tw')) throw new Error('TWSE 503');
    if (url.includes('dgpa.gov.tw')) return makeHtmlResp(DGPA_FIXTURE_2_FULLDAY);
    throw new Error('Unexpected URL: ' + url);
  }},
}});
assert.equal(dgpaWhenTwseDown.isTradingDay, false);
assert.equal(dgpaWhenTwseDown.source, 'dgpa_nds');

// 9d. DGPA HTTP 503 / malformed HTML -> fail-open
const dgpaFailOpen = await checkTwseTradingDay({{
  now: new Date('2026-07-23T23:41:00Z'),
  fetchImpl: async (url) => {{
    if (url.includes('dgpa.gov.tw')) return {{ ok: false, status: 503 }};
    return mockTwseFetch(url);
  }},
}});
assert.equal(dgpaFailOpen.isTradingDay, true);
assert.equal(dgpaFailOpen.source, 'twse_rwd_zh');

// 9e. Scheduled TWSE holiday short-circuits before DGPA
const holNoDgpa = await checkTwseTradingDay({{
  now: new Date('2026-12-24T23:41:00Z'), // 2026-12-25 TST
  fetchImpl: async (url) => {{
    if (url.includes('dgpa.gov.tw')) throw new Error('DGPA must not be fetched on TWSE holiday');
    return mockTwseFetch(url);
  }},
}});
assert.equal(holNoDgpa.isTradingDay, false);
assert.equal(holNoDgpa.source, 'twse_rwd_zh');

// 10. r2 regression tests for all 8 DGPA fix categories (100% Python parity)
const makeTaipeiHtml = (cellHtml, updateLine = '更新時間：2026/07/24 08:00:00') =>
  `<HTML><BODY><div class="Header_YMD">115年 07月 24日 天然災害停止上班及上課情形</div><div>${{updateLine}}</div><TABLE><TBODY class="Table_Body"><TR><TD><FONT>臺北市</FONT></TD><TD>${{cellHtml}}</TD></TR></TBODY></TABLE></BODY></HTML>`;

// 10.1 Inline </FONT> must NOT split clauses; <br clear="all"> MUST split
for (const inlineHtml of [
  '<FONT>明天</FONT><FONT color=red>停止上班、停止上課。</FONT>',
  '<FONT>陽明山國小:</FONT><FONT color=red>今天停止上班、停止上課。</FONT>',
  '<FONT>今天下午</FONT><FONT color=red>停止上班、停止上課。</FONT>',
  '<FONT>今天未達</FONT><FONT color=red>停止上班及上課標準。</FONT>',
]) {{
  const r = parseDgpaTaipeiWorkSuspension(makeTaipeiHtml(inlineHtml), '2026-07-24');
  assert.equal(r.ok, true);
  assert.equal(r.isClosed, false, 'Inline font split bug: ' + inlineHtml);
}}
assert.equal(
  parseDgpaTaipeiWorkSuspension(
    makeTaipeiHtml('<FONT>尚未列入警戒區。</FONT><br clear="all"><FONT>明天停止上班、停止上課。</FONT>', '更新時間：2026/07/23 20:00:00'),
    '2026-07-24'
  ).isClosed,
  true
);

// 10.2 Morning suspension + afternoon normal/resume -> CLOSED; morning normal + afternoon suspension -> OPEN
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天上午停止上班、停止上課，下午照常上班、照常上課。'), '2026-07-24').isClosed, true);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天上午停止上班、停止上課，下午恢復上班、上課。'), '2026-07-24').isClosed, true);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天上午照常上班、照常上課，下午停止上班、停止上課。'), '2026-07-24').isClosed, false);

// 10.3 Sub-area colon filter preserves city-wide closures with notes/URLs/timestamps
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天停止上班、停止上課。（備註：詳見本府官網）'), '2026-07-24').isClosed, true);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天停止上班、停止上課。詳情請見 https://www.gov.taipei'), '2026-07-24').isClosed, true);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天停止上班、停止上課。(發布時間：08:00)'), '2026-07-24').isClosed, true);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('陽明山國小:今天上午08:00起停止上班、停止上課。'), '2026-07-24').isClosed, false);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('陽明山國小：今天停止上班、停止上課。'), '2026-07-24').isClosed, false);

// 10.4 Short-form negations -> OPEN
for (const negClause of [
  '今天未達停班停課標準。',
  '今天未達停班標準。',
  '今天無停班停課。',
  '今天不停班、不停課。',
  '今天照常辦公、停止上課。',
]) {{
  assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml(negClause), '2026-07-24').isClosed, false);
}}

// 10.5 ReDoS linear-time guard (< 50 ms on pathological unclosed tbody)
const evilHtml = '更新時間：2026/07/24 08:00:00 <tbody ' + 'class=foo '.repeat(5000) + 'Table_Body ' + 'x=1 '.repeat(5000);
const t0 = performance.now();
const evilRes = parseDgpaTaipeiWorkSuspension(evilHtml, '2026-07-24');
const elapsedMs = performance.now() - t0;
assert.equal(evilRes.ok, false);
assert.ok(elapsedMs < 50, `Node ReDoS regression: ${{elapsedMs.toFixed(2)}} ms`);

// 10.6 Full-width digits and slash normalization
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天１２時起停止上班、停止上課。'), '2026-07-24').isClosed, false);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天０８：００起停止上班、停止上課。'), '2026-07-24').isClosed, true);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('７月２４日停止上班、停止上課。', '更新時間：2026/07/23 20:00:00'), '2026-07-24').isClosed, true);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('７／２４停止上班、停止上課。', '更新時間：2026/07/23 20:00:00'), '2026-07-24').isClosed, true);

// 10.7 Parenthesized relative dates
const parenHtml = makeTaipeiHtml('明(24)日停止上班、停止上課。', '更新時間：2026/07/23 20:00:00');
assert.equal(parseDgpaTaipeiWorkSuspension(parenHtml, '2026-07-23').isClosed, false);
assert.equal(parseDgpaTaipeiWorkSuspension(parenHtml, '2026-07-24').isClosed, true);

// 10.8 Hardening: single-pass decodeHtmlEntities, OOR entity, entity in 更新時間, ROC slash, 24h 開始
const oorRes = parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('&#99999999;今天停止上班&amp;#39;。'), '2026-07-24');
assert.equal(oorRes.isClosed, true);
assert.ok(oorRes.matchedClause.includes('&#39;'), 'Double-unescape regression: ' + oorRes.matchedClause);

assert.equal(
  parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天停止上班、停止上課。', '更新時間&#65306;2026/07/24 08:00:00'), '2026-07-24').isClosed,
  true
);
const rocSlashHtml = makeTaipeiHtml('115/07/24停止上班、停止上課。', '更新時間：2025/07/24 08:00:00');
assert.equal(parseDgpaTaipeiWorkSuspension(rocSlashHtml, '2025-07-24').isClosed, false);
assert.equal(parseDgpaTaipeiWorkSuspension(rocSlashHtml, '2026-07-24').isClosed, true);
assert.equal(parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天14:00開始停止上班、停止上課。'), '2026-07-24').isClosed, false);

// 11. r3 regression tests: 4 ReDoS payloads (< 100 ms), CSS class token matching, Taipei-first scan, note prefixes, Unicode/entities, period split
const redosPayloads = [
  ['10k_unclosed_tbody', '更新時間：2026/07/24 08:00:00 ' + '<tbody '.repeat(10000), false],
  ['10k_unclosed_tr', '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body">' + '<tr>'.repeat(10000) + '</tbody>', true],
  ['10k_unclosed_td', '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body"><tr>' + '<td>'.repeat(10000) + '</tr></tbody>', true],
  ['20k_open_angles', '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body"><tr><td>臺北市</td><td>' + '<'.repeat(20000) + '</td></tr></tbody>', true],
];
for (const [label, payload, expectedOk] of redosPayloads) {{
  const tStart = performance.now();
  const r = parseDgpaTaipeiWorkSuspension(payload, '2026-07-24');
  const ms = performance.now() - tStart;
  assert.equal(r.ok, expectedOk, `${{label}}: unexpected ok=${{r.ok}}`);
  assert.ok(ms < 100, `Node ReDoS regression (${{label}}): ${{ms.toFixed(2)}} ms`);
}}

// 11.2 Exact CSS class token matching
const htmlTbodyCollision =
  '更新時間：2026/07/24 08:00:00 ' +
  '<tbody class="MyTable_Body2"><tr><td>臺北市</td><td>照常上班</td></tr></tbody>' +
  '<tbody data-class="Table_Body"><tr><td>臺北市</td><td>照常上班</td></tr></tbody>' +
  '<tbody class="foo Table_Body bar"><tr><td>臺北市</td><td>今天停止上班。</td></tr></tbody>';
assert.equal(parseDgpaTaipeiWorkSuspension(htmlTbodyCollision, '2026-07-24').isClosed, true);

const htmlTbodyFakeOnly =
  '更新時間：2026/07/24 08:00:00 ' +
  '<tbody class="MyTable_Body2"><tr><td>臺北市</td><td>照常上班</td></tr></tbody>' +
  '<tbody data-class="Table_Body"><tr><td>臺北市</td><td>照常上班</td></tr></tbody>';
assert.equal(parseDgpaTaipeiWorkSuspension(htmlTbodyFakeOnly, '2026-07-24').ok, false);

const htmlHeaderCollision =
  '<div class="MyHeader_YMD2">民國114年01月01日</div>' +
  '<div data-class="Header_YMD">民國114年02月02日</div>' +
  '<div class="Header_YMD">民國115年07月24日</div>' +
  '<tbody class="Table_Body"><tr><td>臺北市</td><td>今天停止上班。</td></tr></tbody>';
const hdrColRes = parseDgpaTaipeiWorkSuspension(htmlHeaderCollision, '2026-07-24');
assert.equal(hdrColRes.ok, true);
assert.equal(hdrColRes.pageDate, '2026-07-24');
assert.equal(hdrColRes.isClosed, true);

// 11.3 Scan Taipei row BEFORE "無停班停課訊息" short-circuit
const htmlNoMsgOther =
  '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body">' +
  '<!-- 無停班停課訊息 -->' +
  '<tr><td>嘉義縣</td><td>無停班停課訊息</td></tr>' +
  '<tr><td>臺北市</td><td>今天停止上班、停止上課。</td></tr>' +
  '</tbody>';
assert.equal(parseDgpaTaipeiWorkSuspension(htmlNoMsgOther, '2026-07-24').isClosed, true);

const htmlNoMsgCommentOnly =
  '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body">' +
  '<!-- 無停班停課訊息 -->' +
  '<tr><td>嘉義縣</td><td>照常上班</td></tr>' +
  '</tbody>';
const commentOnlyRes = parseDgpaTaipeiWorkSuspension(htmlNoMsgCommentOnly, '2026-07-24');
assert.equal(commentOnlyRes.ok, true);
assert.equal(commentOnlyRes.isClosed, false);
assert.ok(commentOnlyRes.reason.includes('未列臺北市'));

// 11.4 Leading note/citywide prefix keywords
for (const prefix of ['備註', '說明', '公告', '全區', '全市']) {{
  assert.equal(
    parseDgpaTaipeiWorkSuspension(makeTaipeiHtml(`${{prefix}}：今天停止上班、停止上課。`), '2026-07-24').isClosed,
    true,
    `Prefix dropped: ${{prefix}}`
  );
}}

// 11.5 Full Unicode / HTML entity parity (fullwidth hyphen, ZWSP, BOM, emsp/ensp, null/surrogate)
const fwHyphenRes = parseDgpaTaipeiWorkSuspension(
  makeTaipeiHtml('２０２６－０７－２４停止上班。', '更新時間：２０２６－０７－２４ ０８：００：００'),
  '2026-07-24'
);
assert.equal(fwHyphenRes.ok, true);
assert.equal(fwHyphenRes.isClosed, true);

for (const [cityHtml, clauseHtml] of [
  ['臺\\u200b北市', '今天停止\\u200b上班、停止上課。'],
  ['\\ufeff臺北市', '今天停止上班、停止上課。'],
  ['臺&emsp;北&ensp;市', '今天停止上班、停止上課。'],
]) {{
  const htmlUni = `更新時間：2026/07/24 08:00:00 <tbody class="Table_Body"><tr><td>${{cityHtml}}</td><td>${{clauseHtml}}</td></tr></tbody>`;
  assert.equal(parseDgpaTaipeiWorkSuspension(htmlUni, '2026-07-24').isClosed, true);
}}

const nullEntRes = parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天停止上班&#0;'), '2026-07-24');
assert.equal(nullEntRes.isClosed, true);
assert.equal(nullEntRes.matchedClause, '今天停止上班\\uFFFD');

const surrogateEntRes = parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天停止上班&#xD800;'), '2026-07-24');
assert.equal(surrogateEntRes.isClosed, true);
assert.equal(surrogateEntRes.matchedClause, '今天停止上班\\uFFFD');

// 11.6 Period-separated morning suspension + afternoon normal -> CLOSED
assert.equal(
  parseDgpaTaipeiWorkSuspension(makeTaipeiHtml('今天上午停止上班、停止上課。下午照常上班、照常上課。'), '2026-07-24').isClosed,
  true
);

console.log('ALL_NODE_WORKER_TESTS_PASSED');
"""

    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_script],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "ALL_NODE_WORKER_TESTS_PASSED" in proc.stdout


def test_python_dgpa_r2_regression_fixes():
    import time

    def make_html(cell_html: str, update_line: str = "更新時間：2026/07/24 08:00:00") -> str:
        return (
            '<HTML><BODY><div class="Header_YMD">115年 07月 24日 天然災害停止上班及上課情形</div>'
            f"<div>{update_line}</div>"
            f'<TABLE><TBODY class="Table_Body"><TR><TD><FONT>臺北市</FONT></TD><TD>{cell_html}</TD></TR></TBODY></TABLE></BODY></HTML>'
        )

    # 1. Inline </FONT> & <br clear="all">
    for inline_html in (
        "<FONT>明天</FONT><FONT color=red>停止上班、停止上課。</FONT>",
        "<FONT>陽明山國小:</FONT><FONT color=red>今天停止上班、停止上課。</FONT>",
        "<FONT>今天下午</FONT><FONT color=red>停止上班、停止上課。</FONT>",
        "<FONT>今天未達</FONT><FONT color=red>停止上班及上課標準。</FONT>",
    ):
        assert checker.parse_dgpa_taipei_work_suspension(make_html(inline_html), "2026-07-24")["is_closed"] is False
    assert checker.parse_dgpa_taipei_work_suspension(
        make_html('<FONT>尚未列入警戒區。</FONT><br clear="all"><FONT>明天停止上班、停止上課。</FONT>', "更新時間：2026/07/23 20:00:00"),
        "2026-07-24",
    )["is_closed"] is True

    # 2. Morning suspension + afternoon normal/resume
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天上午停止上班、停止上課，下午照常上班、照常上課。"), "2026-07-24")["is_closed"] is True
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天上午停止上班、停止上課，下午恢復上班、上課。"), "2026-07-24")["is_closed"] is True
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天上午照常上班、照常上課，下午停止上班、停止上課。"), "2026-07-24")["is_closed"] is False

    # 3. Sub-area colon filter
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天停止上班、停止上課。（備註：詳見本府官網）"), "2026-07-24")["is_closed"] is True
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天停止上班、停止上課。詳情請見 https://www.gov.taipei"), "2026-07-24")["is_closed"] is True
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天停止上班、停止上課。(發布時間：08:00)"), "2026-07-24")["is_closed"] is True
    assert checker.parse_dgpa_taipei_work_suspension(make_html("陽明山國小:今天上午08:00起停止上班、停止上課。"), "2026-07-24")["is_closed"] is False

    # 4. Short-form negations
    for neg in ("今天未達停班停課標準。", "今天未達停班標準。", "今天無停班停課。", "今天不停班、不停課。"):
        assert checker.parse_dgpa_taipei_work_suspension(make_html(neg), "2026-07-24")["is_closed"] is False

    # 5. ReDoS linear-time guard (< 50 ms)
    evil_html = "更新時間：2026/07/24 08:00:00 <tbody " + "class=foo " * 5000 + "Table_Body " + "x=1 " * 5000
    t0 = time.perf_counter()
    res_evil = checker.parse_dgpa_taipei_work_suspension(evil_html, "2026-07-24")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res_evil["ok"] is False
    assert elapsed_ms < 50.0, f"Python ReDoS regression: {elapsed_ms:.2f} ms"

    # 6. Full-width digits & slash
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天１２時起停止上班、停止上課。"), "2026-07-24")["is_closed"] is False
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天０８：００起停止上班、停止上課。"), "2026-07-24")["is_closed"] is True
    assert checker.parse_dgpa_taipei_work_suspension(make_html("７月２４日停止上班、停止上課。", "更新時間：2026/07/23 20:00:00"), "2026-07-24")["is_closed"] is True

    # 7. Parenthesized relative dates
    paren_html = make_html("明(24)日停止上班、停止上課。", "更新時間：2026/07/23 20:00:00")
    assert checker.parse_dgpa_taipei_work_suspension(paren_html, "2026-07-23")["is_closed"] is False
    assert checker.parse_dgpa_taipei_work_suspension(paren_html, "2026-07-24")["is_closed"] is True

    # 8. Entity in 更新時間, ROC slash date, 24h 開始
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天停止上班、停止上課。", "更新時間&#65306;2026/07/24 08:00:00"), "2026-07-24")["is_closed"] is True
    roc_html = make_html("115/07/24停止上班、停止上課。", "更新時間：2025/07/24 08:00:00")
    assert checker.parse_dgpa_taipei_work_suspension(roc_html, "2025-07-24")["is_closed"] is False
    assert checker.parse_dgpa_taipei_work_suspension(roc_html, "2026-07-24")["is_closed"] is True
    assert checker.parse_dgpa_taipei_work_suspension(make_html("今天14:00開始停止上班、停止上課。"), "2026-07-24")["is_closed"] is False


def test_python_dgpa_r3_regression_fixes():
    import time

    def make_html(cell_html: str, update_line: str = "更新時間：2026/07/24 08:00:00") -> str:
        return (
            '<HTML><BODY><div class="Header_YMD">115年 07月 24日 天然災害停止上班及上課情形</div>'
            f"<div>{update_line}</div>"
            f'<TABLE><TBODY class="Table_Body"><TR><TD><FONT>臺北市</FONT></TD><TD>{cell_html}</TD></TR></TBODY></TABLE></BODY></HTML>'
        )

    # 1. All 4 ReDoS payloads must finish in < 100 ms
    redos_payloads = [
        ("10k_unclosed_tbody", "更新時間：2026/07/24 08:00:00 " + "<tbody " * 10000, False),
        ("10k_unclosed_tr", '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body">' + "<tr>" * 10000 + "</tbody>", True),
        ("10k_unclosed_td", '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body"><tr>' + "<td>" * 10000 + "</tr></tbody>", True),
        ("20k_open_angles", '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body"><tr><td>臺北市</td><td>' + "<" * 20000 + "</td></tr></tbody>", True),
    ]
    for label, payload, expected_ok in redos_payloads:
        t0 = time.perf_counter()
        res = checker.parse_dgpa_taipei_work_suspension(payload, "2026-07-24")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert res["ok"] is expected_ok, f"{label}: unexpected ok={res['ok']}"
        assert elapsed_ms < 100.0, f"Python ReDoS regression ({label}): {elapsed_ms:.2f} ms"

    # 2. Exact CSS class token matching
    html_tbody_collision = (
        '更新時間：2026/07/24 08:00:00 '
        '<tbody class="MyTable_Body2"><tr><td>臺北市</td><td>照常上班</td></tr></tbody>'
        '<tbody data-class="Table_Body"><tr><td>臺北市</td><td>照常上班</td></tr></tbody>'
        '<tbody class="foo Table_Body bar"><tr><td>臺北市</td><td>今天停止上班。</td></tr></tbody>'
    )
    assert checker.parse_dgpa_taipei_work_suspension(html_tbody_collision, "2026-07-24")["is_closed"] is True

    html_tbody_fake_only = (
        '更新時間：2026/07/24 08:00:00 '
        '<tbody class="MyTable_Body2"><tr><td>臺北市</td><td>照常上班</td></tr></tbody>'
        '<tbody data-class="Table_Body"><tr><td>臺北市</td><td>照常上班</td></tr></tbody>'
    )
    assert checker.parse_dgpa_taipei_work_suspension(html_tbody_fake_only, "2026-07-24")["ok"] is False

    html_header_collision = (
        '<div class="MyHeader_YMD2">民國114年01月01日</div>'
        '<div data-class="Header_YMD">民國114年02月02日</div>'
        '<div class="Header_YMD">民國115年07月24日</div>'
        '<tbody class="Table_Body"><tr><td>臺北市</td><td>今天停止上班。</td></tr></tbody>'
    )
    res_hdr = checker.parse_dgpa_taipei_work_suspension(html_header_collision, "2026-07-24")
    assert res_hdr["ok"] is True
    assert res_hdr["page_date"] == "2026-07-24"
    assert res_hdr["is_closed"] is True

    # 3. Scan Taipei row BEFORE "無停班停課訊息" short-circuit
    html_no_msg_other = (
        '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body">'
        "<!-- 無停班停課訊息 -->"
        "<tr><td>嘉義縣</td><td>無停班停課訊息</td></tr>"
        "<tr><td>臺北市</td><td>今天停止上班、停止上課。</td></tr>"
        "</tbody>"
    )
    assert checker.parse_dgpa_taipei_work_suspension(html_no_msg_other, "2026-07-24")["is_closed"] is True

    html_no_msg_comment_only = (
        '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body">'
        "<!-- 無停班停課訊息 -->"
        "<tr><td>嘉義縣</td><td>照常上班</td></tr>"
        "</tbody>"
    )
    res_comment_only = checker.parse_dgpa_taipei_work_suspension(html_no_msg_comment_only, "2026-07-24")
    assert res_comment_only["ok"] is True
    assert res_comment_only["is_closed"] is False
    assert "未列臺北市" in res_comment_only["reason"]

    # 4. Leading note/citywide prefix keywords
    for prefix in ("備註", "說明", "公告", "全區", "全市"):
        assert checker.parse_dgpa_taipei_work_suspension(
            make_html(f"{prefix}：今天停止上班、停止上課。"), "2026-07-24"
        )["is_closed"] is True

    # 5. Unicode & HTML entity parity
    res_fw = checker.parse_dgpa_taipei_work_suspension(
        make_html("２０２６－０７－２４停止上班。", "更新時間：２０２６－０７－２４ ０８：００：００"),
        "2026-07-24",
    )
    assert res_fw["ok"] is True
    assert res_fw["is_closed"] is True

    for city_html, clause_html in (
        ("臺\u200b北市", "今天停止\u200b上班、停止上課。"),
        ("\ufeff臺北市", "今天停止上班、停止上課。"),
        ("臺&emsp;北&ensp;市", "今天停止上班、停止上課。"),
    ):
        html_uni = (
            '更新時間：2026/07/24 08:00:00 <tbody class="Table_Body">'
            f"<tr><td>{city_html}</td><td>{clause_html}</td></tr></tbody>"
        )
        assert checker.parse_dgpa_taipei_work_suspension(html_uni, "2026-07-24")["is_closed"] is True

    res_null = checker.parse_dgpa_taipei_work_suspension(make_html("今天停止上班&#0;"), "2026-07-24")
    assert res_null["is_closed"] is True
    assert res_null["matched_clause"] == "今天停止上班\ufffd"

    res_surrogate = checker.parse_dgpa_taipei_work_suspension(make_html("今天停止上班&#xD800;"), "2026-07-24")
    assert res_surrogate["is_closed"] is True
    assert res_surrogate["matched_clause"] == "今天停止上班\ufffd"

    # 6. Period-separated morning suspension + afternoon normal -> CLOSED
    assert checker.parse_dgpa_taipei_work_suspension(
        make_html("今天上午停止上班、停止上課。下午照常上班、照常上課。"),
        "2026-07-24",
    )["is_closed"] is True


def _load_yaml_file(path: Path) -> dict:
    try:
        import yaml  # type: ignore

        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except ModuleNotFoundError:
        proc = subprocess.run(
            [
                "ruby",
                "-ryaml",
                "-rjson",
                "-e",
                "puts JSON.generate(YAML.safe_load(File.read(ARGV[0]), aliases: true))",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        return json.loads(proc.stdout)


def test_cloudflare_worker_v2_consolidation_retries_alerts_and_health():
    import tomllib

    worker_path = (REPO_ROOT / "cloudflare-cron-dispatcher" / "worker.js").resolve()
    wrangler_path = (REPO_ROOT / "cloudflare-cron-dispatcher" / "wrangler.toml").resolve()
    wrangler_cfg = tomllib.loads(wrangler_path.read_text(encoding="utf-8"))

    # Verify wrangler.toml has exactly 4 consolidated triggers (<= 5 Free plan cap)
    cron_matches = wrangler_cfg["triggers"]["crons"]
    assert cron_matches == [
        "41,48 23 * * SUN-THU",
        "41,48 9 * * MON-FRI",
        "8 10 * * MON-FRI",
        "35 21 * * FRI",
    ]
    assert len(cron_matches) <= 5

    js_script = f"""
import assert from 'node:assert/strict';
import {{ pathToFileURL }} from 'node:url';

const mod = await import(pathToFileURL({json.dumps(str(worker_path))}).href);
const {{
  WORKER_VERSION,
  ACTIVE_SCHEDULES_UTC,
  normalizeCron,
  resolveTargetsForCron,
  shouldCheckTradingDayForCron,
  triggerWorkflow,
  handleScheduled,
}} = mod;
const workerDefault = mod.default;

// 1. Normalization: case, extra spaces, leading zeros, Quartz numeric aliases
assert.equal(normalizeCron('  41,48   23 * * sun-thu '), '41,48 23 * * SUN-THU');
assert.equal(normalizeCron('41,48 09 * * 2-6'), '41,48 9 * * MON-FRI');
assert.equal(normalizeCron('08 10 * * 2-6'), '8 10 * * MON-FRI');
assert.equal(normalizeCron('41 23 * * 1-5'), '41 23 * * SUN-THU');
assert.equal(normalizeCron('35 21 * * 6'), '35 21 * * FRI');
assert.equal(shouldCheckTradingDayForCron('35 21 * * 6'), false);
assert.equal(shouldCheckTradingDayForCron('35 21 * * fri'), false);
assert.equal(shouldCheckTradingDayForCron('8 10 * * MON-FRI'), true);

// 2. Consolidated cron time-slot routing (exact & +2m drift tolerance)
const rAm41 = resolveTargetsForCron('41,48 23 * * SUN-THU', new Date('2026-12-23T23:41:00Z'));
assert.equal(rAm41.targets.length, 1);
assert.equal(rAm41.targets[0].repo, 'jaykao1115/twse-premarket-brief');
assert.deepEqual(rAm41.targets[0].inputs, {{ skip_if_exists: 'true' }});

const rAm41Drift = resolveTargetsForCron('41,48 23 * * 1-5', new Date('2026-12-23T23:43:00Z'));
assert.equal(rAm41Drift.targets[0].repo, 'jaykao1115/twse-premarket-brief');

const rAm48 = resolveTargetsForCron('41,48 23 * * SUN-THU', new Date('2026-12-23T23:48:00Z'));
assert.equal(rAm48.targets.length, 1);
assert.equal(rAm48.targets[0].repo, 'jaykao1115/twse-pulse');
assert.deepEqual(rAm48.targets[0].inputs, {{ session: 'premarket', dry_run: 'false', skip_if_exists: 'true' }});

const rPm41 = resolveTargetsForCron('41,48 9 * * mon-fri', new Date('2026-12-24T09:41:00Z'));
assert.equal(rPm41.targets[0].repo, 'jaykao1115/twse-postmarket-brief');
assert.deepEqual(rPm41.targets[0].inputs, {{ skip_if_exists: 'true' }});

const rPm48 = resolveTargetsForCron('41,48 9 * * 2-6', new Date('2026-12-24T09:49:00Z'));
assert.equal(rPm48.targets[0].repo, 'jaykao1115/twse-pulse');
assert.deepEqual(rPm48.targets[0].inputs, {{ session: 'postmarket', dry_run: 'false', skip_if_exists: 'true' }});

// Unmatched slot on consolidated cron returns empty with reason
const rWrongHour = resolveTargetsForCron('41,48 9 * * MON-FRI', new Date('2026-12-24T12:00:00Z'));
assert.equal(rWrongHour.targets.length, 0);
assert.equal(rWrongHour.reason, 'unmatched_time_slot');

// 3. 4th repo: twse-daytrade-dashboard & legacy cron compatibility
const rDash = resolveTargetsForCron('8 10 * * MON-FRI', new Date('2026-12-24T10:08:00Z'));
assert.equal(rDash.targets.length, 1);
assert.equal(rDash.targets[0].repo, 'jaykao1115/twse-daytrade-dashboard');
assert.equal(rDash.targets[0].workflow, 'sync-pulse-watchlist.yml');
assert.deepEqual(rDash.targets[0].inputs, {{ skip_if_exists: 'true' }});

const rLegacyPre = resolveTargetsForCron('30 22 * * SUN-THU', new Date('2026-12-23T22:30:00Z'));
assert.equal(rLegacyPre.targets[0].repo, 'jaykao1115/twse-premarket-brief');

const rWeekly = resolveTargetsForCron('35 21 * * FRI', new Date('2026-12-25T21:35:00Z'));
assert.equal(rWeekly.targets[0].workflow, 'weekly-review.yml');
assert.deepEqual(rWeekly.targets[0].inputs, {{ mode: 'propose', skip_if_exists: 'true' }});

// 4. triggerWorkflow retries on 429 & 502 with exponential backoff, succeeds on 3rd attempt
const sleepCalls = [];
let attempts = 0;
const retryRes = await triggerWorkflow(
  {{ GITHUB_PAT: 'pat-test' }},
  rDash.targets[0],
  async (_url, init) => {{
    attempts += 1;
    assert.ok(init.signal, 'AbortSignal.timeout must be attached');
    if (attempts === 1) return {{ ok: false, status: 502, text: async () => 'Bad Gateway' }};
    if (attempts === 2) return {{ ok: false, status: 429, text: async () => 'Rate Limited' }};
    return {{ ok: true, status: 204, text: async () => '' }};
  }},
  {{ maxAttempts: 3, baseDelayMs: 50, sleepImpl: async (ms) => {{ sleepCalls.push(ms); }} }}
);
assert.equal(retryRes.status, 204);
assert.equal(retryRes.attempts, 3);
assert.deepEqual(sleepCalls, [50, 100]);

// 5. triggerWorkflow does NOT retry on 401/403/404/422
for (const status of [401, 403, 404, 422]) {{
  let calls = 0;
  await assert.rejects(
    () =>
      triggerWorkflow(
        {{ GITHUB_PAT: 'pat-test' }},
        rDash.targets[0],
        async () => {{
          calls += 1;
          return {{ ok: false, status, text: async () => 'Client Error' }};
        }},
        {{ maxAttempts: 3, baseDelayMs: 10, sleepImpl: async () => {{ throw new Error('must not sleep'); }} }}
      ),
    new RegExp(`HTTP ${{status}}`)
  );
  assert.equal(calls, 1, `HTTP ${{status}} must not retry`);
}}

// 6. Fatal failure triggers Telegram alert & default.scheduled throws Exception
const origFetch = globalThis.fetch;
try {{
  const tgCalls = [];
  globalThis.fetch = async (url, init) => {{
    const s = String(url);
    if (s.includes('api.telegram.org')) {{
      tgCalls.push({{ url: s, body: JSON.parse(init.body) }});
      return new Response(JSON.stringify({{ ok: true }}), {{ status: 200 }});
    }}
    if (s.includes('twse.com.tw')) {{
      return new Response(JSON.stringify({json.dumps(SAMPLE_RWD_ZH_2026)}), {{ status: 200 }});
    }}
    if (s.includes('dgpa.gov.tw')) {{
      return new Response({json.dumps(DGPA_FIXTURE_1_NORMAL)}, {{ status: 200 }});
    }}
    if (s.includes('api.github.com')) {{
      return new Response('Bad credentials', {{ status: 401 }});
    }}
    throw new Error('Unexpected URL: ' + s);
  }};

  // 6a. Missing PAT throws & sends Telegram alert
  await assert.rejects(
    () =>
      workerDefault.scheduled(
        {{ cron: '8 10 * * MON-FRI', scheduledTime: Date.parse('2026-12-24T10:08:00Z') }},
        {{ TELEGRAM_BOT_TOKEN: 'bot-secret', TELEGRAM_CHAT_ID: '12345' }},
        {{ waitUntil: () => {{}} }}
      ),
    /Missing GITHUB_PAT/
  );
  assert.equal(tgCalls.length, 1);
  assert.ok(tgCalls[0].body.text.includes('GITHUB_PAT'));

  // 6b. Unknown cron throws & sends Telegram alert
  await assert.rejects(
    () =>
      workerDefault.scheduled(
        {{ cron: '0 0 * * *', scheduledTime: Date.parse('2026-12-24T00:00:00Z') }},
        {{ GITHUB_PAT: 'pat', TELEGRAM_BOT_TOKEN: 'bot-secret', TELEGRAM_CHAT_ID: '12345' }},
        {{ waitUntil: () => {{}} }}
      ),
    /No dispatch targets/
  );
  assert.equal(tgCalls.length, 2);

  // 6c. HTTP 401 dispatch error throws & sends Telegram alert
  await assert.rejects(
    () =>
      workerDefault.scheduled(
        {{ cron: '8 10 * * MON-FRI', scheduledTime: Date.parse('2026-12-24T10:08:00Z') }},
        {{ GITHUB_PAT: 'expired-pat', TELEGRAM_BOT_TOKEN: 'bot-secret', TELEGRAM_CHAT_ID: '12345' }},
        {{ waitUntil: () => {{}} }}
      ),
    /HTTP 401/
  );
  assert.equal(tgCalls.length, 3);
  assert.ok(tgCalls[2].body.text.includes('twse-daytrade-dashboard'));
}} finally {{
  globalThis.fetch = origFetch;
}}

// 7. Enriched fetch() health JSON (never exposes secrets)
const healthResp1 = await workerDefault.fetch(new Request('https://example.workers.dev/'), {{
  GITHUB_PAT: 'ghp_super_secret',
  TELEGRAM_BOT_TOKEN: 'tg_secret',
  TELEGRAM_CHAT_ID: '99999',
}});
const health1 = await healthResp1.json();
const health1Text = JSON.stringify(health1);
assert.equal(health1.service, 'twse-cron-dispatcher');
assert.equal(health1.version, WORKER_VERSION);
assert.equal(health1.status, 'ok');
assert.equal(health1.pat_configured, true);
assert.equal(health1.telegram_alert_configured, true);
assert.deepEqual(health1.schedules_utc, ACTIVE_SCHEDULES_UTC);
assert.equal(health1.schedules_utc.length, 4);
assert.equal(health1.targets_summary.length, 6);
assert.ok(!health1Text.includes('ghp_super_secret'));
assert.ok(!health1Text.includes('tg_secret'));
assert.ok(!health1Text.includes('99999'));

const healthResp2 = await workerDefault.fetch(new Request('https://example.workers.dev/'), {{}});
const health2 = await healthResp2.json();
assert.equal(health2.pat_configured, false);
assert.equal(health2.telegram_alert_configured, false);

console.log('ALL_WORKER_V2_TESTS_PASSED');
"""

    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_script],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node v2 test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "ALL_WORKER_V2_TESTS_PASSED" in proc.stdout


def test_pulse_workflows_yaml_and_schedule_contracts():
    daily_path = REPO_ROOT / ".github" / "workflows" / "daily-pulse-sync.yml"
    deploy_path = REPO_ROOT / ".github" / "workflows" / "deploy-cron-dispatcher.yml"

    daily = _load_yaml_file(daily_path)
    on_block = daily.get("on") or daily.get(True) or daily.get("true")
    crons = [item["cron"] for item in on_block["schedule"]]
    assert crons == ["53 23 * * 0-4", "53 9 * * 1-5"]

    dispatch_inputs = on_block["workflow_dispatch"]["inputs"]
    assert set(["session", "dry_run", "skip_if_exists", "force_run"]).issubset(dispatch_inputs.keys())
    assert daily["concurrency"]["cancel-in-progress"] is False

    raw_daily = daily_path.read_text(encoding="utf-8")
    assert '"53 9 * * 1-5"' in raw_daily
    assert '--date "$TARGET_DATE"' in raw_daily
    assert 'if [ "$HOUR" -lt 14 ]; then' in raw_daily
    assert 'if [ "$SESSION" = "postmarket" ] && [ "$HOUR" -lt 14 ]; then' in raw_daily
    assert "+refs/heads/main:refs/remotes/origin/main" in raw_daily
    assert "git rev-parse --verify origin/main" in raw_daily
    assert "git pull --rebase --autostash origin main" in raw_daily
    assert "sleep 5" in raw_daily

    deploy = _load_yaml_file(deploy_path)
    deploy_on = deploy.get("on") or deploy.get(True) or deploy.get("true")
    assert "workflow_dispatch" in deploy_on
    assert "cloudflare-cron-dispatcher/**" in deploy_on["push"]["paths"]


def test_daily_pulse_sync_dedup_midnight_meta_malformed_json_and_authoritative_origin(tmp_path):
    import os

    daily = _load_yaml_file(REPO_ROOT / ".github" / "workflows" / "daily-pulse-sync.yml")
    steps = daily["jobs"]["sync-and-deploy"]["steps"]
    dedup_script = next(s["run"] for s in steps if s.get("id") == "dedup")

    bare = tmp_path / "origin.git"
    work = tmp_path / "work"
    runner = tmp_path / "runner"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["git", "clone", str(bare), str(work)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "-C", str(work), "config", "user.name", "test"], check=True)
    subprocess.run(["git", "-C", str(work), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(work), "checkout", "-b", "main"], check=True, stderr=subprocess.DEVNULL)

    (work / "public" / "data" / "history").mkdir(parents=True)
    # 1. Midnight-crossed Dec 30 postmarket run stamped updated_at_taipei=2026-12-31 01:30 but trade_date=115/12/30
    (work / "public" / "data" / "history" / "2026-12-30_postmarket.json").write_text("{}", encoding="utf-8")
    (work / "public" / "data" / "meta.json").write_text(
        json.dumps(
            {
                "session": "postmarket",
                "updated_at_taipei": "2026-12-31 01:30 Asia/Taipei",
                "trade_date": "115/12/30",
                "t86_date": "20261230",
            }
        ),
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(work), "add", "."], check=True)
    subprocess.run(["git", "-C", str(work), "commit", "-m", "midnight dec30"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["git", "-C", str(work), "push", "-u", "origin", "main"], check=True, stderr=subprocess.DEVNULL)

    subprocess.run(
        ["git", "clone", "--depth=1", "-b", "main", str(bare), str(runner)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def run_dedup(target_date: str, session: str, tag: str) -> dict[str, str]:
        gh_out = tmp_path / f"gh_out_{tag}.txt"
        gh_out.write_text("", encoding="utf-8")
        env = os.environ.copy()
        env.update(
            {
                "GITHUB_OUTPUT": str(gh_out),
                "EVENT_NAME": "workflow_dispatch",
                "SKIP_IF_EXISTS_INPUT": "true",
                "FORCE_RUN_INPUT": "false",
                "SESSION": session,
                "TARGET_DATE": target_date,
            }
        )
        proc = subprocess.run(
            ["bash", "-euo", "pipefail", "-c", dedup_script],
            cwd=str(runner),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"dedup failed ({tag}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        out: dict[str, str] = {}
        for line in gh_out.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k] = v
        return out

    # Must NOT falsely skip Dec 31 postmarket when meta.json only has Dec 30 trade_date!
    assert run_dedup("2026-12-31", "postmarket", "midnight_dec31")["skip"] == "false"
    # Dec 30 postmarket IS already synced
    assert run_dedup("2026-12-30", "postmarket", "dec30_hit")["skip"] == "true"

    # 2. Malformed meta.json MUST NOT crash dedup (rc=0, skip=false)
    (work / "public" / "data" / "meta.json").write_text("{corrupted json!!!", encoding="utf-8")
    subprocess.run(["git", "-C", str(work), "add", "public/data/meta.json"], check=True)
    subprocess.run(["git", "-C", str(work), "commit", "-m", "corrupt meta"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["git", "-C", str(work), "push", "origin", "main"], check=True, stderr=subprocess.DEVNULL)
    assert run_dedup("2026-12-31", "postmarket", "corrupt_meta")["skip"] == "false"

    # 3. Deleted history file on origin/main after checkout MUST NOT fall back to stale local working tree
    subprocess.run(
        ["git", "-C", str(work), "rm", "public/data/history/2026-12-30_postmarket.json"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    subprocess.run(["git", "-C", str(work), "commit", "-m", "rm dec30 hist"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["git", "-C", str(work), "push", "origin", "main"], check=True, stderr=subprocess.DEVNULL)
    assert (runner / "public" / "data" / "history" / "2026-12-30_postmarket.json").exists()
    assert run_dedup("2026-12-30", "postmarket", "deleted_origin_hist")["skip"] == "false"

    # 4. Premarket meta.json with updated_at_taipei matching target_date still skips cleanly
    (work / "public" / "data" / "meta.json").write_text(
        json.dumps(
            {
                "session": "premarket",
                "updated_at_taipei": "2026-12-31 07:48 Asia/Taipei",
                "trade_date": "115/12/30",
            }
        ),
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(work), "add", "public/data/meta.json"], check=True)
    subprocess.run(["git", "-C", str(work), "commit", "-m", "premarket dec31"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["git", "-C", str(work), "push", "origin", "main"], check=True, stderr=subprocess.DEVNULL)
    assert run_dedup("2026-12-31", "premarket", "premarket_hit")["skip"] == "true"


def test_cloudflare_worker_telegram_token_redaction_and_whitespace_scheduled_time():
    worker_url = (REPO_ROOT / "cloudflare-cron-dispatcher" / "worker.js").resolve().as_uri()
    js_script = f"""
import assert from 'node:assert/strict';
const mod = await import({json.dumps(worker_url)});
const {{ sendTelegramAlert, resolveScheduledNow }} = mod;

// 1. sendTelegramAlert redacts bot token from thrown fetch errors in both logs and return value
const secretToken = '123456:ABC-DEF_secret_bot_token';
const logged = [];
const origErr = console.error;
console.error = (...args) => logged.push(args.join(' '));
let alertRes;
try {{
  alertRes = await sendTelegramAlert(
    {{ TELEGRAM_BOT_TOKEN: secretToken, TELEGRAM_CHAT_ID: '999' }},
    'Test failure alert',
    async (url) => {{
      throw new Error(`connect ECONNREFUSED ${{url}} (retry ${{url}})`);
    }}
  );
}} finally {{
  console.error = origErr;
}}
assert.equal(alertRes.sent, false);
assert.ok(!alertRes.error.includes(secretToken), 'token leaked in return error: ' + alertRes.error);
assert.ok(alertRes.error.includes('[REDACTED]'), 'expected [REDACTED] placeholder: ' + alertRes.error);
assert.ok(!logged.join('\\n').includes(secretToken), 'token leaked in console.error logs');

// 2. resolveScheduledNow treats whitespace-only scheduledTime as absent (falls back to ~now, NOT epoch 0)
const before = Date.now();
const resolvedWhitespace = resolveScheduledNow({{ cron: '41,48 23 * * SUN-THU', scheduledTime: '   ' }});
const after = Date.now();
assert.ok(
  resolvedWhitespace.getTime() >= before - 50 && resolvedWhitespace.getTime() <= after + 50,
  `Whitespace scheduledTime coerced to wrong date: ${{resolvedWhitespace.toISOString()}}`
);
assert.notEqual(resolvedWhitespace.getUTCFullYear(), 1970);

// Valid numeric & padded numeric strings still parse accurately
const expectedMs = Date.parse('2026-12-31T09:41:00Z');
assert.equal(resolveScheduledNow({{ scheduledTime: `  ${{expectedMs}}  ` }}).getTime(), expectedMs);

console.log('WORKER_DEFENSE_IN_DEPTH_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_script],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node defense-in-depth test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "WORKER_DEFENSE_IN_DEPTH_OK" in proc.stdout


