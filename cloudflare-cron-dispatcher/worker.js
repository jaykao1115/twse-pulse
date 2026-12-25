/**
 * Cloudflare Worker Cron Trigger — 準點觸發台股盤前／盤後簡報與 TWSE Pulse
 *
 * 透過 GitHub REST API `workflow_dispatch` 觸發（約 3 秒內啟動，完全避開 GitHub Actions `schedule` 1~2 小時排隊延遲）：
 * - 41 23 * * 0-4 (UTC) = 週一～週五 07:41 TST → 觸發 twse-premarket-brief（約 07:45 送達 Telegram）
 * - 41 9  * * 1-5 (UTC) = 週一～週五 17:41 TST → 觸發 twse-postmarket-brief（約 17:45 送達 Telegram）
 * - 48 23 * * 0-4 (UTC) = 週一～週五 07:48 TST → 觸發 twse-pulse (premarket)
 * - 48 9  * * 1-5 (UTC) = 週一～週五 17:48 TST → 觸發 twse-pulse (postmarket)
 * - 35 21 * * 5   (UTC) = 週六 05:35 TST → 觸發 twse-postmarket-brief (weekly-review，台指期週五夜盤收盤後)
 *
 * 必要 Secret（於 Cloudflare Workers 設定）：
 * - GITHUB_PAT: Fine-grained Personal Access Token，僅需授予上述 3 個 repo 的 Actions: Read and write 權限
 */

export const DISPATCH_MAP = {
  // 週一～週五 07:41 TST（UTC 週日～週四 23:41，提前 4 分鐘啟動，約 07:45 推播 Telegram）
  "41 23 * * SUN-THU": [
    {
      repo: "jaykao1115/twse-premarket-brief",
      workflow: "daily-premarket.yml",
      ref: "main",
      inputs: {},
    },
  ],
  // 週一～週五 17:41 TST（UTC 週一～週五 09:41，提前 4 分鐘啟動，約 17:45 推播 Telegram）
  "41 9 * * MON-FRI": [
    {
      repo: "jaykao1115/twse-postmarket-brief",
      workflow: "daily-postmarket.yml",
      ref: "main",
      inputs: {},
    },
  ],
  // 週一～週五 07:48 TST（更新 TWSE Pulse 盤前快照與模擬帳本）
  "48 23 * * SUN-THU": [
    {
      repo: "jaykao1115/twse-pulse",
      workflow: "daily-pulse-sync.yml",
      ref: "main",
      inputs: { session: "premarket", dry_run: "false" },
    },
  ],
  // 週一～週五 17:48 TST（更新 TWSE Pulse 盤後快照、模擬帳本與 TDCC）
  "48 9 * * MON-FRI": [
    {
      repo: "jaykao1115/twse-pulse",
      workflow: "daily-pulse-sync.yml",
      ref: "main",
      inputs: { session: "postmarket", dry_run: "false" },
    },
  ],
  // 週六 05:35 TST（UTC 週五 21:35，台指期週五夜盤收盤後執行每週策略檢討與模型優化提案）
  "35 21 * * FRI": [
    {
      repo: "jaykao1115/twse-postmarket-brief",
      workflow: "weekly-review.yml",
      ref: "main",
      inputs: { mode: "propose" },
    },
  ],
};

// 週排程（週六 05:35 TST）不以「今日是否開盤」攔截，改由 weekly-review.yml 檢查整週一至週五窗口
export const WEEKLY_CRONS = new Set(["35 21 * * FRI"]);

export function shouldCheckTradingDayForCron(cron) {
  return !WEEKLY_CRONS.has(cron);
}

/**
 * 判定 TWSE RWD ZH holidaySchedule 單列是否為休市日（與 Python 模組規則完全一致）。
 */
export function isTwseClosureRow(name, desc) {
  const nameStr = String(name ?? "").trim();
  const descStr = String(desc ?? "").trim();
  if (nameStr.includes("開始交易")) {
    return false;
  }
  if (nameStr.includes("最後交易")) {
    if (descStr.includes("最後交易")) {
      return false;
    }
    return (
      descStr.includes("無交易") ||
      descStr.includes("休市") ||
      descStr.includes("不交易")
    );
  }
  return true;
}

/**
 * 以 UTC+8（Asia/Taipei，台灣無日光節約時間）計算當地日期與星期。
 */
export function getTaipeiDateInfo(now = new Date()) {
  const d = now instanceof Date ? now : new Date(now);
  const taipeiMs = d.getTime() + 8 * 60 * 60 * 1000;
  const tp = new Date(taipeiMs);
  const year = tp.getUTCFullYear();
  const month = String(tp.getUTCMonth() + 1).padStart(2, "0");
  const day = String(tp.getUTCDate()).padStart(2, "0");
  const dayOfWeek = tp.getUTCDay(); // 0=Sun, 1=Mon, ..., 6=Sat
  const isWeekend = dayOfWeek === 0 || dayOfWeek === 6;
  return {
    dateStr: `${year}-${month}-${day}`,
    year,
    dayOfWeek,
    isWeekend,
  };
}

export function parseExtraClosedDates(raw) {
  if (!raw) return new Set();
  const tokens = String(raw)
    .split(/[,;\s]+/)
    .map((s) => s.trim())
    .filter((s) => /^\d{4}-\d{2}-\d{2}$/.test(s));
  return new Set(tokens);
}

/**
 * 檢查台北當日是否為 TWSE 開盤日（供每日 4 組 cron 做前置防禦性攔截）。
 * 網路或 TWSE API 異常時採 fail-open，交由各 repo 的 GitHub Actions 守衛做最終權威判定。
 */
export async function checkTwseTradingDay({
  now = new Date(),
  env = {},
  fetchImpl = fetch,
} = {}) {
  const { dateStr, year, isWeekend } = getTaipeiDateInfo(now);

  if (isWeekend) {
    return {
      isTradingDay: false,
      targetDate: dateStr,
      reason: "週末休市",
      source: "weekday_rule",
    };
  }

  const extraClosed = parseExtraClosedDates(env.TWSE_EXTRA_CLOSED_DATES);
  if (extraClosed.has(dateStr)) {
    return {
      isTradingDay: false,
      targetDate: dateStr,
      reason: "臨時休市（自訂休市日）",
      source: "env_override",
    };
  }

  const url = `https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?response=json&date=${year}0101`;
  try {
    const fetchInit = {
      headers: {
        "User-Agent": "twse-cron-dispatcher-worker/1.0",
        Accept: "application/json, text/plain, */*",
      },
    };
    if (
      typeof AbortSignal !== "undefined" &&
      typeof AbortSignal.timeout === "function"
    ) {
      fetchInit.signal = AbortSignal.timeout(10000);
    }
    const resp = await fetchImpl(url, fetchInit);
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const payload = await resp.json();
    if (
      !payload ||
      String(payload.stat || "").toLowerCase() !== "ok" ||
      !Array.isArray(payload.data) ||
      payload.data.length === 0
    ) {
      return {
        isTradingDay: true,
        targetDate: dateStr,
        reason: "TWSE 行事曆無資料，採 fail-open 交由 GitHub Actions 檢核",
        source: "fallback_fail_open",
      };
    }

    for (const row of payload.data) {
      if (!Array.isArray(row) || row.length < 2) continue;
      const rowDate = String(row[0] ?? "").trim();
      if (rowDate !== dateStr) continue;
      const name = String(row[1] ?? "").trim();
      const desc = row.length > 2 ? String(row[2] ?? "").trim() : "";
      if (isTwseClosureRow(name, desc)) {
        const cleanName = name.replace(/。+$/, "") || "台股休市";
        return {
          isTradingDay: false,
          targetDate: dateStr,
          reason: `台股休市（${cleanName}）`,
          source: "twse_rwd_zh",
        };
      }
    }

    return {
      isTradingDay: true,
      targetDate: dateStr,
      reason: "正常交易日",
      source: "twse_rwd_zh",
    };
  } catch (err) {
    console.warn(
      `⚠️ [twse-cron-dispatcher] TWSE 行事曆查詢失敗 (${err?.message || err})，採 fail-open 交由 GitHub Actions 檢核。`
    );
    return {
      isTradingDay: true,
      targetDate: dateStr,
      reason: "TWSE 行事曆查詢失敗，採 fail-open 交由 GitHub Actions 檢核",
      source: "fallback_fail_open",
    };
  }
}

export async function triggerWorkflow(env, target, fetchImpl = fetch) {
  const url = `https://api.github.com/repos/${target.repo}/actions/workflows/${target.workflow}/dispatches`;
  const resp = await fetchImpl(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_PAT}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "twse-cron-dispatcher-worker/1.0",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      ref: target.ref || "main",
      inputs: target.inputs || {},
    }),
  });

  if (!resp.ok) {
    const errText = await resp.text();
    throw new Error(
      `Dispatch failed for ${target.repo}/${target.workflow}: HTTP ${resp.status} ${errText}`
    );
  }
  return { repo: target.repo, workflow: target.workflow, status: resp.status };
}

function resolveScheduledNow(controller, explicitNow) {
  if (explicitNow != null) {
    return explicitNow instanceof Date ? explicitNow : new Date(explicitNow);
  }
  const rawScheduledTime = controller?.scheduledTime;
  if (rawScheduledTime != null && rawScheduledTime !== "") {
    const candidate =
      rawScheduledTime instanceof Date
        ? rawScheduledTime
        : new Date(
            typeof rawScheduledTime === "number"
              ? rawScheduledTime
              : Number.isFinite(Number(rawScheduledTime))
                ? Number(rawScheduledTime)
                : rawScheduledTime
          );
    if (Number.isFinite(candidate.getTime())) {
      return candidate;
    }
  }
  return new Date();
}

export async function handleScheduled(
  controller,
  env,
  { now, fetchImpl = fetch } = {}
) {
  const effectiveNow = resolveScheduledNow(controller, now);
  const cron = controller.cron;
  const targets = DISPATCH_MAP[cron];
  if (!targets || targets.length === 0) {
    console.log(`No dispatch targets configured for cron: ${cron}`);
    return { skipped: true, reason: "unknown_cron", dispatched: [] };
  }
  if (!env.GITHUB_PAT) {
    console.error("Missing GITHUB_PAT secret in Cloudflare Worker environment");
    return { skipped: true, reason: "missing_pat", dispatched: [] };
  }

  if (shouldCheckTradingDayForCron(cron)) {
    const check = await checkTwseTradingDay({
      now: effectiveNow,
      env,
      fetchImpl,
    });
    if (!check.isTradingDay) {
      console.log(
        `[SKIP] ${check.targetDate} 台股未開盤（${check.reason}，來源：${check.source}），略過 cron: ${cron}`
      );
      return { skipped: true, check, dispatched: [] };
    }
  }

  const results = await Promise.allSettled(
    targets.map((t) => triggerWorkflow(env, t, fetchImpl))
  );
  const dispatched = [];
  for (const r of results) {
    if (r.status === "fulfilled") {
      console.log(
        `✅ Dispatched: ${r.value.repo}/${r.value.workflow} (HTTP ${r.value.status})`
      );
      dispatched.push(r.value);
    } else {
      console.error(`❌ ${r.reason}`);
    }
  }
  return { skipped: false, dispatched };
}

export default {
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(handleScheduled(controller, env));
  },

  async fetch(request) {
    return new Response(
      JSON.stringify(
        {
          service: "twse-cron-dispatcher",
          status: "ok",
          schedules_utc: Object.keys(DISPATCH_MAP),
        },
        null,
        2
      ),
      { headers: { "Content-Type": "application/json; charset=utf-8" } }
    );
  },
};
