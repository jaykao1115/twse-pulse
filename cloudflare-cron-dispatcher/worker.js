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

const DISPATCH_MAP = {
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

async function triggerWorkflow(env, target) {
  const url = `https://api.github.com/repos/${target.repo}/actions/workflows/${target.workflow}/dispatches`;
  const resp = await fetch(url, {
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

export default {
  async scheduled(controller, env, ctx) {
    const cron = controller.cron;
    const targets = DISPATCH_MAP[cron];
    if (!targets || targets.length === 0) {
      console.log(`No dispatch targets configured for cron: ${cron}`);
      return;
    }
    if (!env.GITHUB_PAT) {
      console.error("Missing GITHUB_PAT secret in Cloudflare Worker environment");
      return;
    }

    ctx.waitUntil(
      Promise.allSettled(targets.map((t) => triggerWorkflow(env, t))).then((results) => {
        for (const r of results) {
          if (r.status === "fulfilled") {
            console.log(`✅ Dispatched: ${r.value.repo}/${r.value.workflow} (HTTP ${r.value.status})`);
          } else {
            console.error(`❌ ${r.reason}`);
          }
        }
      })
    );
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
