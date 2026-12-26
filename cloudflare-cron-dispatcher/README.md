# TWSE 準點排程觸發器（Cloudflare Worker Cron Trigger / cron-job.org）

GitHub Actions 內建 `schedule` 在高負載時段常延遲 1～2 小時；改由免費外部排程定時呼叫 GitHub `workflow_dispatch` API，可在 **3 秒內準點啟動**，讓盤前簡報於 **07:45 TST**、盤後簡報於 **17:45 TST** 準時送達 Telegram（GitHub 內建排程仍保留並加上防重複推播守衛作為備援）。

---

## 步驟 1：建立 GitHub Fine-Grained Personal Access Token（最小權限）
1. 前往 GitHub：**Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**。
2. **Repository access**：選擇 **Only select repositories**，勾選：
   - `jaykao1115/twse-premarket-brief`
   - `jaykao1115/twse-postmarket-brief`
   - `jaykao1115/twse-pulse`
3. **Repository permissions**：僅需將 **Actions** 設為 **Read and write**（其他全留 `No access`）。
4. 建立後複製 Token（格式為 `github_pat_...`）。

---

## 步驟 2（方案 A — 推薦）：免費部署 Cloudflare Worker Cron Trigger

### 網頁介面 2 分鐘部署（免裝 CLI）
1. 登入 [Cloudflare Dashboard](https://dash.cloudflare.com/) → **Workers & Pages → Create → Create Worker**，命名為 `twse-cron-dispatcher` → **Deploy**。
2. 點選 **Edit code**，將本目錄的 [`worker.js`](./worker.js) 完整貼上並點 **Deploy**。
3. 進入該 Worker 的 **Settings → Variables and Secrets → Add**：
   - Type：**Secret**
   - Variable name：`GITHUB_PAT`
   - Value：貼上步驟 1 的 `github_pat_...` → **Save**。
4. 進入 **Settings → Trigger Events → Cron Triggers → Add Cron Trigger**，依序新增以下 5 組 UTC 排程：
   - `41 23 * * SUN-THU`（週一～週五 **07:41 TST** → 盤前簡報約 **07:45** 送達）
   - `41 9 * * MON-FRI`（週一～週五 **17:41 TST** → 盤後簡報約 **17:45** 送達）
   - `48 23 * * SUN-THU`（週一～週五 **07:48 TST** → TWSE Pulse 盤前同步）
   - `48 9 * * MON-FRI`（週一～週五 **17:48 TST** → TWSE Pulse 盤後同步）
   - `35 21 * * FRI`（週六 **05:35 TST**，台指期週五夜盤收盤後 → 每週策略檢討 `weekly-review.yml`）

### 或使用 Wrangler CLI 部署
```bash
cd cloudflare-cron-dispatcher
npx wrangler secret put GITHUB_PAT
npx wrangler deploy
```

---

## 步驟 2（方案 B — 備選）：免費使用 cron-job.org
若偏好純網頁設定，可在 [cron-job.org](https://cron-job.org/) 建立 2 個 POST 任務（時區直接選 `Asia/Taipei`）：

1. **盤前簡報（週一～週五 07:41）**：
   - URL：`https://api.github.com/repos/jaykao1115/twse-premarket-brief/actions/workflows/daily-premarket.yml/dispatches`
   - Method：`POST`
   - Headers：
     - `Authorization: Bearer <您的 GITHUB_PAT>`
     - `Accept: application/vnd.github+json`
     - `Content-Type: application/json`
   - Body：`{"ref":"main"}`
2. **盤後簡報（週一～週五 17:41）**：
   - URL：`https://api.github.com/repos/jaykao1115/twse-postmarket-brief/actions/workflows/daily-postmarket.yml/dispatches`
   - Method / Headers / Body 同上。

> **不會重複推播**：`daily-premarket.yml` 與 `daily-postmarket.yml` 已內建 `schedule` 同日去重守衛，只要 Cloudflare Worker / cron-job.org 當日已成功產出歸檔，GitHub 備援排程就會自動略過；萬一外部排程失效，GitHub 備援排程仍會自動補跑。

---

## 台股休市日自動略過機制（Defense-in-Depth）

- **每日 4 組排程**（`41 23 * * SUN-THU`、`41 9 * * MON-FRI`、`48 23 * * SUN-THU`、`48 9 * * MON-FRI`）：`worker.js` 在呼叫 GitHub `workflow_dispatch` 前會先以 `Asia/Taipei` 日期依序檢核：
  1. 週末規則與 `TWSE_EXTRA_CLOSED_DATES`（可選 Worker 環境變數，以逗號分隔 `YYYY-MM-DD`，用於手動覆寫臨時休市）。
  2. TWSE 官方開休市行事曆（`rwd/zh/holidaySchedule`），涵蓋國定假日與農曆春節僅辦理結算交割日。
  3. **行政院人事行政總處（DGPA）天然災害停止上班及上課公告**（`https://www.dgpa.gov.tw/typh/daily/nds.html`）：依臺灣證券交易所《天然災害侵襲處理措施》第 1 條第 (1)–(3) 項，當**臺北市**全體公教機關宣布當日**全日**或**上午**停止上班（如颱風假）時自動判定台股休市並略過派發；僅停課、下午／晚上停班、單一學校／局部區域停班或其他縣市停班則維持開盤。可透過 Worker 環境變數 `TWSE_ENABLE_DGPA_CHECK=false` 停用（預設啟用）。
- **每週策略檢討排程**（`35 21 * * FRI` = 週六 05:35 TST → `weekly-review.yml`）：**不**以「當日是否開盤」攔截，改由 `weekly-review.yml` 檢查當週一至週五是否至少有 1 個交易日（避免週五遇假日如 12/25 行憲紀念日時誤略過整週檢討）。
- **網路異常採 Fail-Open**：若 Cloudflare Worker 查詢 TWSE 或人事行政總處逾時、失敗或頁面結構異常，會於日誌輸出警告並放行派發，由各 repo 的 GitHub Actions 早期守衛進行最終權威檢核。
- **提醒：需重新部署 Worker 才會生效**：更新本目錄 `worker.js` 並不會自動同步至線上 Cloudflare Worker；若希望在 Worker 層也提早略過（節省 GitHub Actions 啟動次數），請執行 `npx wrangler deploy` 或於 Cloudflare Dashboard 重新貼上部署。即使尚未重新部署，3 個 repo 的 GitHub Actions 亦已內建同級休市日守衛（含人事行政總處停班檢核），休市日仍不會執行後續排程與推播。
