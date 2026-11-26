# TWSE Pulse v2.5｜台股每日觀察站（Antigravity 自動排程版）

完整轉移自 Gemini Canvas 建立的 **TWSE Pulse v2.5（OpenAPI + T86 三大法人籌碼實時版）**，並升級為 **GitHub Actions 每日雙時段自動同步 + GitHub Pages 自動部署 + Telegram 籌碼快訊推播**：

- **盤前同步（08:00 TST）**：`cron: '0 0 * * 1-5'`，確保開盤前完成最新交易日與 T86 資料快照
- **盤後同步（18:00 TST）**：`cron: '0 10 * * 1-5'`，收盤後與三大法人籌碼公布完畢立即抓取 6 支官方端點、更新網頁並推播 Telegram
- **零 CORS 秒開體驗**：網頁啟動自動優先載入排程產生的 `./data/latest.json` 官方快照，同時完整保留原本的 **Cloudflare Worker Proxy 即時同步**、**指定 T86 日期重抓** 與 **拖放匯入 JSON** 功能！

## 啟用步驟（GitHub Pages + Telegram）

1. 將本專案推送到你的 GitHub 儲存庫（例如 `twse-pulse`）。
2. 於 GitHub 儲存庫進入 **Settings → Pages → Build and deployment → Source**，選擇 **GitHub Actions**。
3. 於 **Settings → Secrets and variables → Actions** 新增以下 Secrets：
   - `TELEGRAM_BOT_TOKEN`：Telegram Bot Token
   - `TELEGRAM_CHAT_ID`：接收通知的 Chat ID
4. 進入 **Actions → Daily TWSE Pulse Sync & Deploy** 點擊 **Run workflow** 即可立即完成首次同步與部署！

## 本機開發與預覽
```bash
# 抓取即時 6 支 TWSE 官方端點快照
python3 scripts/fetch_twse_snapshot.py --session postmarket

# 啟動本機靜態伺服器預覽
python3 -m http.server 8080 --directory public
```

> 免責聲明：本平台僅彙整公開盤後資訊與客觀統計，不構成任何投資買賣建議，投資人應獨立判斷並自負風險。
