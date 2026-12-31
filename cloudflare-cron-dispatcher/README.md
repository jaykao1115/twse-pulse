# TWSE 準點排程觸發器（Cloudflare Worker Cron Trigger / cron-job.org）

GitHub Actions 內建 `schedule` 在高負載時段常延遲 1～8 小時；改由免費外部排程定時呼叫 GitHub `workflow_dispatch` API，可在 **3 秒內準點啟動**，讓 4 大台股專案準時送達與同步（各 repo 仍保留 GitHub 內建 `schedule` 備援與同日防重複守衛）。

> **Cloudflare Workers Free 帳號上限提醒**：Workers Free 方案每個帳號最多支援 **5 組 Cron Triggers**。本專案將 6 個排程精準整併為 **4 組 Cron Triggers**（覆蓋全部 4 個 GitHub Repo），在免費方案下可一次完整部署並保留 1 組餘裕。

---

## 涵蓋的 4 個 Repository 與 6 組排程

| Cloudflare Cron Trigger (UTC) | 台灣時間 (TST) | 目標 Repository / Workflow | 傳入 `inputs` |
|---|---|---|---|
| `41,48 23 * * SUN-THU` | 週一～週五 **07:41** | `jaykao1115/twse-premarket-brief` / `daily-premarket.yml` | `{"skip_if_exists":"true"}` |
| `41,48 23 * * SUN-THU` | 週一～週五 **07:48** | `jaykao1115/twse-pulse` / `daily-pulse-sync.yml` | `{"session":"premarket","dry_run":"false","skip_if_exists":"true"}` |
| `41,48 9 * * MON-FRI` | 週一～週五 **17:41** | `jaykao1115/twse-postmarket-brief` / `daily-postmarket.yml` | `{"skip_if_exists":"true"}` |
| `41,48 9 * * MON-FRI` | 週一～週五 **17:48** | `jaykao1115/twse-pulse` / `daily-pulse-sync.yml` | `{"session":"postmarket","dry_run":"false","skip_if_exists":"true"}` |
| `8 10 * * MON-FRI` | 週一～週五 **18:08** | `jaykao1115/twse-daytrade-dashboard` / `sync-pulse-watchlist.yml` | `{"skip_if_exists":"true"}` |
| `35 21 * * FRI` | 週六 **05:35** | `jaykao1115/twse-postmarket-brief` / `weekly-review.yml` | `{"mode":"propose","skip_if_exists":"true"}` |

> `worker.js` 亦向下相容舊版單分鐘表達式（`41 23 * * SUN-THU`、`48 23 * * SUN-THU`、`41 9 * * MON-FRI`、`48 9 * * MON-FRI`、`30 22 * * SUN-THU`）以及小寫／多空白／Quartz 數字星期（`1-5`、`2-6`、`6`）。

---

## 步驟 1：建立或檢查 GitHub Fine-Grained Personal Access Token（最小權限）

1. 前往 GitHub：**Settings → Developer settings → Personal access tokens → Fine-grained tokens**。
2. 檢查現有 Token 是否**已過期**；若需重建請點 **Generate new token**（建議設定較長效期並記下到期提醒）。
3. **Repository access**：選擇 **Only select repositories**，務必勾選全部 **4 個** repo：
   - `jaykao1115/twse-premarket-brief`
   - `jaykao1115/twse-postmarket-brief`
   - `jaykao1115/twse-pulse`
   - `jaykao1115/twse-daytrade-dashboard`
4. **Repository permissions**：僅需將 **Actions** 設為 **Read and write**（其他全留 `No access`）。
5. 建立後複製 Token（格式為 `github_pat_...`）。

---

## 步驟 2（方案 A — 推薦）：免費部署 Cloudflare Worker Cron Trigger

### 網頁介面 2 分鐘部署（免裝 CLI）
1. 登入 [Cloudflare Dashboard](https://dash.cloudflare.com/) → **Workers & Pages** → 開啟（或新建）名為 `twse-cron-dispatcher` 的 Worker。
2. 點選 **Edit code**，將本目錄的 [`worker.js`](./worker.js) 完整覆貼並點 **Deploy**。
3. 進入該 Worker 的 **Settings → Variables and Secrets → Add**：
   - **必要 Secret**：
     - Type：**Secret**
     - Variable name：`GITHUB_PAT`
     - Value：貼上步驟 1 的 `github_pat_...` → **Save**。
   - **強烈建議（失敗即時告警 Secret）**：
     - `TELEGRAM_BOT_TOKEN`（Secret）
     - `TELEGRAM_CHAT_ID`（Secret）
     - 設定後，只要 `GITHUB_PAT` 過期（HTTP 401/403）、權限不足或 GitHub API 派發失敗，Worker 會立即發送 Telegram 告警並於 Cloudflare Dashboard 標記 `Outcome: Exception`（不再靜默吞掉錯誤）。
   - *註：新版 Cloudflare Variables & Secrets 介面儲存 Secret 後，請務必點選 **Deploy / Save and deploy** 以使新密鑰立即套用至線上版本。*
4. 進入 **Settings → Trigger Events → Cron Triggers**：
   - 移除舊版多餘的單點觸發器（避免超過 Free 方案 5 組上限）。
   - 依序保留以下 **4 組** UTC 排程：
     1. `41,48 23 * * SUN-THU`
     2. `41,48 9 * * MON-FRI`
     3. `8 10 * * MON-FRI`
     4. `35 21 * * FRI`

### 或使用 Wrangler CLI 部署
```bash
cd cloudflare-cron-dispatcher
npx wrangler secret put GITHUB_PAT
# 選用：啟用派發失敗 Telegram 告警
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_CHAT_ID
npx wrangler deploy
```

### 或啟用 GitHub Actions 自動部署（選用）
本 repo 已提供 `.github/workflows/deploy-cron-dispatcher.yml`：
- 若在 `jaykao1115/twse-pulse` 設定 Repository Secrets：`CLOUDFLARE_API_TOKEN`（Workers Scripts: Edit 權限）與 `CLOUDFLARE_ACCOUNT_ID`，每次修改 `cloudflare-cron-dispatcher/**` 推送至 `main`（或手動觸發該 workflow）即會自動執行 `wrangler deploy`。
- 若尚未設定上述兩組 Secret，workflow 會安全略過並顯示提示，不會造成建置失敗。

---

## 步驟 3：上線驗證清單（必做）

1. **健康檢查端點**：開啟 Worker 的 `https://twse-cron-dispatcher.<your-subdomain>.workers.dev/`，確認回傳 JSON 包含：
   - `"version": "2.0.0"`
   - `"status": "ok"`
   - `"pat_configured": true`
   - `"telegram_alert_configured": true`（若有設定告警）
   - `"schedules_utc"` 列出全部 4 組排程且 `"targets_summary"` 包含全部 4 個 repo（6 個目標）。
2. **確認 Cron Triggers**：在 Cloudflare Dashboard → Worker → **Settings → Trigger Events → View events**，確認 Cron 執行紀錄顯示 `Outcome: Ok`（若為 `Exception` 代表 PAT 過期／權限不足／API 失敗，請查看 Logs 並更新 `GITHUB_PAT`）。
   - *註：Cloudflare 官方文件說明修改 Cron Triggers 後最長需約 15 分鐘完成全球生效。*
3. **確認 GitHub Actions 出現 `workflow_dispatch` 紀錄**：下個交易日 07:41 / 07:48 / 17:41 / 17:48 / 18:08 TST 後，至 4 個 repo 的 Actions 頁面確認事件來源為 **`workflow_dispatch`**（非延遲後的 `schedule`）。

---

## 步驟 2（方案 B — 備選）：免費使用 cron-job.org

若偏好純網頁設定，可在 [cron-job.org](https://cron-job.org/) 建立 POST 任務（時區直接選 `Asia/Taipei`）：

- Request URL 範本：
  `https://api.github.com/repos/<owner>/<repo>/actions/workflows/<workflow>/dispatches`
  - `twse-premarket-brief`（07:41）：`https://api.github.com/repos/jaykao1115/twse-premarket-brief/actions/workflows/daily-premarket.yml/dispatches`
  - `twse-postmarket-brief`（17:41）：`https://api.github.com/repos/jaykao1115/twse-postmarket-brief/actions/workflows/daily-postmarket.yml/dispatches`
  - `twse-pulse`（07:48 / 17:48）：`https://api.github.com/repos/jaykao1115/twse-pulse/actions/workflows/daily-pulse-sync.yml/dispatches`
  - `twse-daytrade-dashboard`（18:08）：`https://api.github.com/repos/jaykao1115/twse-daytrade-dashboard/actions/workflows/sync-pulse-watchlist.yml/dispatches`
  - `twse-postmarket-brief` 每週檢討（週六 05:35）：`https://api.github.com/repos/jaykao1115/twse-postmarket-brief/actions/workflows/weekly-review.yml/dispatches`
- Headers：
  - `Authorization: Bearer <您的 GITHUB_PAT>`
  - `Accept: application/vnd.github+json`
  - `Content-Type: application/json`
- Body：
  - `twse-premarket-brief`（07:41）：`{"ref":"main","inputs":{"skip_if_exists":"true"}}`
  - `twse-postmarket-brief`（17:41）：`{"ref":"main","inputs":{"skip_if_exists":"true"}}`
  - `twse-pulse`（07:48 / 17:48）：`{"ref":"main","inputs":{"session":"premarket","dry_run":"false","skip_if_exists":"true"}}`（盤後改為 `"postmarket"`）
  - `twse-daytrade-dashboard`（18:08）：`{"ref":"main","inputs":{"skip_if_exists":"true"}}`
  - `twse-postmarket-brief` 每週檢討（週六 05:35）：`{"ref":"main","inputs":{"mode":"propose","skip_if_exists":"true"}}`

> **不會重複推播**：4 個 repo 的全部排程 workflow 皆已加上 `concurrency` 序列化與同日去重守衛（`schedule` 或 `skip_if_exists=true` 時皆會檢查最新 `origin/main` 歸檔）；只要 Cloudflare Worker 準點完成，晚 5～6 分鐘觸發的 GitHub 備援排程就會自動略過；萬一外部排程失效，GitHub 備援排程仍會自動補跑。

---

## 台股休市日自動略過機制（Defense-in-Depth）

- **每日排程**（`41,48 23 * * SUN-THU`、`41,48 9 * * MON-FRI`、`8 10 * * MON-FRI`）：`worker.js` 在呼叫 GitHub `workflow_dispatch` 前會先以 `Asia/Taipei` 日期依序檢核：
  1. 週末規則與 `TWSE_EXTRA_CLOSED_DATES`（可選 Worker 環境變數，以逗號分隔 `YYYY-MM-DD`，用於手動覆寫臨時休市）。
  2. TWSE 官方開休市行事曆（`rwd/zh/holidaySchedule`），涵蓋國定假日與農曆春節僅辦理結算交割日。
  3. **行政院人事行政總處（DGPA）天然災害停止上班及上課公告**（`https://www.dgpa.gov.tw/typh/daily/nds.html`）：依臺灣證券交易所《天然災害侵襲處理措施》第 1 條第 (1)–(3) 項，當**臺北市**全體公教機關宣布當日**全日**或**上午**停止上班（如颱風假）時自動判定台股休市並略過派發；僅停課、下午／晚上停班、單一學校／局部區域停班或其他縣市停班則維持開盤。可透過 Worker 環境變數 `TWSE_ENABLE_DGPA_CHECK=false` 停用（預設啟用）。
- **每週策略檢討排程**（`35 21 * * FRI` = 週六 05:35 TST → `weekly-review.yml`）：**不**以「當日是否開盤」攔截，改由 `weekly-review.yml` 檢查當週一至週五是否至少有 1 個交易日（避免週五遇假日如 12/25 行憲紀念日時誤略過整週檢討）。
- **網路異常採 Fail-Open 與指數退避重試**：
  - 若查詢 TWSE 或人事行政總處逾時／失敗，採 fail-open 放行並交由各 repo 的 GitHub Actions 守衛把關。
  - 呼叫 GitHub `workflow_dispatch` API 附帶 10 秒逾時（`AbortSignal.timeout(10000)`）與最多 3 次指數退避重試（僅針對網路錯誤、逾時、HTTP 429 與 5xx；HTTP 401/403/404/422 立即失敗不重試並觸發告警）。
- **提醒：若未設定 Cloudflare 自動部署 Secret，更新本目錄 `worker.js` 後仍需手動重新部署至線上 Cloudflare Worker 才會生效。**
