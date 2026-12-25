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

// 5. Mocked TWSE RWD ZH payload for 2026 & 2027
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

// Weekly cron (35 21 * * FRI = Sat 05:35 TST) -> NEVER blocked by weekend/today check
const weeklyRun = await handleScheduled(
  {{ cron: '35 21 * * FRI' }},
  {{ GITHUB_PAT: 'test-token' }},
  {{
    now: new Date('2026-12-25T21:35:00Z'), // Sat 2026-12-26 05:35 TST
    fetchImpl: async (url) => {{
      if (url.includes('twse.com.tw')) {{
        throw new Error('weekly cron must not check today trading day');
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
