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

export const DGPA_NDS_URL = "https://www.dgpa.gov.tw/typh/daily/nds.html";

export function parseExtraClosedDates(raw) {
  if (!raw) return new Set();
  const tokens = String(raw)
    .split(/[,;\s]+/)
    .map((s) => s.trim())
    .filter((s) => /^\d{4}-\d{2}-\d{2}$/.test(s));
  return new Set(tokens);
}

function isDgpaEnabled(env = {}) {
  const raw = String(env?.TWSE_ENABLE_DGPA_CHECK ?? "true")
    .trim()
    .toLowerCase();
  return !["false", "0", "no", "off"].includes(raw);
}

function makeIsoDate(year, month, day) {
  const y = Number(year);
  const m = Number(month);
  const d = Number(day);
  if (!Number.isInteger(y) || !Number.isInteger(m) || !Number.isInteger(d)) {
    return null;
  }
  const dt = new Date(Date.UTC(y, m - 1, d));
  if (
    dt.getUTCFullYear() !== y ||
    dt.getUTCMonth() !== m - 1 ||
    dt.getUTCDate() !== d
  ) {
    return null;
  }
  return `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

function addDaysIso(isoDate, deltaDays) {
  const parts = String(isoDate).split("-").map(Number);
  if (parts.length !== 3) return null;
  const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + deltaDays));
  return makeIsoDate(
    dt.getUTCFullYear(),
    dt.getUTCMonth() + 1,
    dt.getUTCDate()
  );
}

const NAMED_HTML_ENTITIES = {
  nbsp: " ",
  ensp: " ",
  emsp: " ",
  thinsp: " ",
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
};

const SUBAREA_NON_LOCATION_KEYWORDS = [
  "今天",
  "今日",
  "本日",
  "明天",
  "明日",
  "後天",
  "後日",
  "停止上班",
  "停班",
  "停止辦公",
  "照常",
  "正常",
  "停止上課",
  "未達",
  "無停班",
  "尚未",
  "備註",
  "說明",
  "公告",
  "全區",
  "全市",
];

const DGPA_NEGATION_KEYWORDS = [
  "照常上班",
  "正常上班",
  "照常辦公",
  "正常辦公",
  "恢復上班",
  "未達停止上班",
  "未達停班",
  "尚未達停班",
  "無停班",
  "不停班",
  "不停止上班",
  "未停班",
  "尚未列入警戒區",
];

function normalizeFullwidth(str) {
  return String(str)
    .replace(/[０-９]/g, (ch) => String.fromCharCode(ch.charCodeAt(0) - 0xfee0))
    .replace(/／/g, "/")
    .replace(/－/g, "-");
}

function decodeHtmlEntities(str) {
  return String(str).replace(
    /&(?:#x([0-9a-fA-F]+)|#(\d+)|(nbsp|ensp|emsp|thinsp|amp|lt|gt|quot|apos));/gi,
    (match, hex, dec, named) => {
      if (hex !== undefined) {
        const code = parseInt(hex, 16);
        return Number.isFinite(code) &&
          code >= 1 &&
          code <= 0x10ffff &&
          !(code >= 0xd800 && code <= 0xdfff)
          ? String.fromCodePoint(code)
          : "\uFFFD";
      }
      if (dec !== undefined) {
        const code = Number(dec);
        return Number.isFinite(code) &&
          code >= 1 &&
          code <= 0x10ffff &&
          !(code >= 0xd800 && code <= 0xdfff)
          ? String.fromCodePoint(code)
          : "\uFFFD";
      }
      const key = String(named || "").toLowerCase();
      return NAMED_HTML_ENTITIES[key] ?? match;
    }
  );
}

function stripHtmlText(fragment) {
  const withoutTags = String(fragment).replace(/<[^<>]+>/g, "");
  return normalizeFullwidth(decodeHtmlEntities(withoutTags))
    .replace(/\u00a0/g, " ")
    .replace(/[\u200b-\u200d\ufeff]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizeCityName(name) {
  return String(name)
    .replace(/\s+/g, "")
    .replace(/台/g, "臺")
    .replace(/巿/g, "市");
}

function extractTagBlocks(htmlText, tagName) {
  const openRegex = new RegExp(`<${tagName}\\b[^<>]*>`, "gi");
  const closeRegex = new RegExp(`</${tagName}\\s*>`, "gi");
  const blocks = [];
  let pos = 0;
  while (pos < htmlText.length) {
    openRegex.lastIndex = pos;
    const openMatch = openRegex.exec(htmlText);
    if (!openMatch) break;
    const innerStart = openMatch.index + openMatch[0].length;
    closeRegex.lastIndex = innerStart;
    const closeMatch = closeRegex.exec(htmlText);
    if (!closeMatch) break;
    blocks.push(htmlText.slice(innerStart, closeMatch.index));
    pos = closeMatch.index + closeMatch[0].length;
  }
  return blocks;
}

function extractTagInnerHtmlByClass(htmlText, tagName, classToken) {
  const tokenLower = classToken.toLowerCase();
  const openRegex = new RegExp(`<${tagName}\\b([^<>]*)>`, "gi");
  const classAttrRegex = /(?<![\w-])class\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i;
  const closeRegex = new RegExp(`</${tagName}\\s*>`, "gi");

  let openMatch;
  while ((openMatch = openRegex.exec(htmlText)) !== null) {
    const attrs = openMatch[1];
    const mCls = attrs.match(classAttrRegex);
    if (!mCls) continue;
    const classVal = mCls[1] || mCls[2] || mCls[3] || "";
    const classTokens = classVal.toLowerCase().trim().split(/\s+/);
    if (!classTokens.includes(tokenLower)) continue;

    const innerStart = openMatch.index + openMatch[0].length;
    closeRegex.lastIndex = innerStart;
    const closeMatch = closeRegex.exec(htmlText);
    if (closeMatch) {
      return htmlText.slice(innerStart, closeMatch.index);
    }
    return null;
  }
  return null;
}

function extractDgpaAnchorDate(htmlText) {
  const unescapedHtml = normalizeFullwidth(decodeHtmlEntities(htmlText));
  const mUpdate = unescapedHtml.match(
    /更新時間[:：]\s*(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?:\s+(\d{1,2}:\d{2}(?::\d{2})?))?/
  );
  if (mUpdate) {
    const iso = makeIsoDate(mUpdate[1], mUpdate[2], mUpdate[3]);
    if (iso) {
      const y = String(Number(mUpdate[1])).padStart(4, "0");
      const m = String(Number(mUpdate[2])).padStart(2, "0");
      const d = String(Number(mUpdate[3])).padStart(2, "0");
      const updateTime = mUpdate[4] ? `${y}/${m}/${d} ${mUpdate[4]}` : `${y}/${m}/${d}`;
      return { pageDate: iso, updateTime };
    }
  }

  const headerInner = extractTagInnerHtmlByClass(htmlText, "div", "header_ymd");
  if (headerInner !== null) {
    const headerText = stripHtmlText(headerInner);
    const mRoc = headerText.match(
      /(?:民國\s*)?(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日/
    );
    if (mRoc) {
      const iso = makeIsoDate(Number(mRoc[1]) + 1911, mRoc[2], mRoc[3]);
      if (iso) {
        return { pageDate: iso, updateTime: null };
      }
    }
  }

  return { pageDate: null, updateTime: null };
}

function isSubareaOrSchoolClause(clause) {
  const m = clause.match(/^([^:：]+)[:：](.*)$/);
  if (!m) return false;
  const prefix = m[1].trim();
  const rest = m[2].trim();
  if (/\d{1,2}$/.test(prefix) && /^\d{2}(?!\d)/.test(rest)) {
    return false;
  }
  if (normalizeCityName(prefix) === "臺北市") {
    return false;
  }
  if (/[。，,；;（(）)「」【】]/.test(prefix)) {
    return false;
  }
  if (/https?/i.test(prefix)) {
    return false;
  }
  if (SUBAREA_NON_LOCATION_KEYWORDS.some((k) => prefix.includes(k))) {
    return false;
  }
  return true;
}

function resolveDgpaClauseDate(clause, pageDate) {
  const mYmd = clause.match(/(?<!\d)(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?!\d)/);
  if (mYmd) {
    return makeIsoDate(mYmd[1], mYmd[2], mYmd[3]);
  }

  const mYmdZh = clause.match(
    /(?<!\d)(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日/
  );
  if (mYmdZh) {
    return makeIsoDate(mYmdZh[1], mYmdZh[2], mYmdZh[3]);
  }

  const mRoc = clause.match(
    /(?:民國\s*)?(?<!\d)(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日/
  );
  if (mRoc) {
    return makeIsoDate(Number(mRoc[1]) + 1911, mRoc[2], mRoc[3]);
  }

  const mRocSlash = clause.match(/(?<![\d/])(\d{2,3})\/(\d{1,2})\/(\d{1,2})(?![\d/])/);
  if (mRocSlash) {
    const rocYear = Number(mRocSlash[1]);
    if (rocYear >= 100 && rocYear <= 299) {
      return makeIsoDate(rocYear + 1911, mRocSlash[2], mRocSlash[3]);
    }
  }

  let mMd = clause.match(/(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日/);
  if (!mMd) {
    mMd = clause.match(/(?<![\d/])(\d{1,2})\/(\d{1,2})(?![\d/])/);
  }
  if (mMd) {
    const [pageYear, pageMonth] = pageDate.split("-").map(Number);
    const month = Number(mMd[1]);
    const day = Number(mMd[2]);
    let year = pageYear;
    if (pageMonth === 12 && month === 1) {
      year += 1;
    } else if (pageMonth === 1 && month === 12) {
      year -= 1;
    }
    return makeIsoDate(year, month, day);
  }

  if (
    clause.includes("後天") ||
    clause.includes("後日") ||
    /後\s*[（(]\s*\d{1,2}\s*[）)]\s*日/.test(clause)
  ) {
    return addDaysIso(pageDate, 2);
  }
  if (
    clause.includes("明天") ||
    clause.includes("明日") ||
    /明\s*[（(]\s*\d{1,2}\s*[）)]\s*日/.test(clause)
  ) {
    return addDaysIso(pageDate, 1);
  }
  if (
    clause.includes("今天") ||
    clause.includes("今日") ||
    clause.includes("本日") ||
    /今\s*[（(]\s*\d{1,2}\s*[）)]\s*日/.test(clause)
  ) {
    return pageDate;
  }
  return pageDate;
}

function isTwseClosingDgpaSubclause(subClause) {
  if (DGPA_NEGATION_KEYWORDS.some((k) => subClause.includes(k))) {
    return false;
  }
  if (
    !subClause.includes("停止上班") &&
    !subClause.includes("停班") &&
    !subClause.includes("停止辦公")
  ) {
    return false;
  }
  if (
    subClause.includes("下午") ||
    subClause.includes("晚上") ||
    subClause.includes("晚間") ||
    subClause.includes("夜間") ||
    subClause.includes("中午")
  ) {
    return false;
  }

  let mTime = subClause.match(/(?<!\d)(\d{1,2})[:：](\d{2})\s*(?:起|開始)/);
  if (!mTime) {
    mTime = subClause.match(
      /(?<!\d)(\d{1,2})\s*[時點]\s*(?:\d{1,2}\s*分\s*)?(?:起|開始)/
    );
  }
  if (mTime && Number(mTime[1]) >= 12) {
    return false;
  }

  return true;
}

function isTwseClosingDgpaClause(clause) {
  const subClauses = clause
    .split(/[，,；;。]/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
  return subClauses.some((sub) => isTwseClosingDgpaSubclause(sub));
}

/**
 * 解析人事行政總處 nds.html，判斷目標日期臺北市是否達 TWSE 全日休市標準（Art. 1(1)–(3)）。
 */
export function parseDgpaTaipeiWorkSuspension(html, targetDate) {
  const htmlText = String(html ?? "");
  const targetStr = String(targetDate ?? "").trim();
  const { pageDate, updateTime } = extractDgpaAnchorDate(htmlText);
  if (!pageDate) {
    return {
      ok: false,
      isClosed: false,
      pageDate: null,
      updateTime: null,
      matchedClause: "",
      taipeiClauses: [],
      reason: "無法解析人事行政總處頁面日期",
    };
  }

  const tbodyHtml = extractTagInnerHtmlByClass(htmlText, "tbody", "table_body");
  if (tbodyHtml === null) {
    return {
      ok: false,
      isClosed: false,
      pageDate,
      updateTime,
      matchedClause: "",
      taipeiClauses: [],
      reason: "無法解析人事行政總處停班停課表格（缺少 Table_Body）",
    };
  }

  let taipeiStatusHtml = null;
  for (const rowHtml of extractTagBlocks(tbodyHtml, "tr")) {
    const cells = extractTagBlocks(rowHtml, "td");
    if (cells.length < 2) continue;
    const cityName = normalizeCityName(stripHtmlText(cells[0]));
    if (cityName === "臺北市") {
      taipeiStatusHtml = cells[1];
      break;
    }
  }

  if (taipeiStatusHtml === null) {
    if (stripHtmlText(tbodyHtml).includes("無停班停課訊息")) {
      return {
        ok: true,
        isClosed: false,
        pageDate,
        updateTime,
        matchedClause: "",
        taipeiClauses: [],
        reason: "人事行政總處公告無停班停課訊息",
      };
    }
    return {
      ok: true,
      isClosed: false,
      pageDate,
      updateTime,
      matchedClause: "",
      taipeiClauses: [],
      reason: "人事行政總處公告未列臺北市停班停課訊息",
    };
  }

  const rawSegments = taipeiStatusHtml.split(
    /(?:<br\b[^<>]*>|<\/p>|<\/div>|<\/li>|\r?\n)/i
  );
  const taipeiClauses = rawSegments
    .map((seg) => stripHtmlText(seg))
    .filter((text) => text.length > 0);

  for (const clause of taipeiClauses) {
    if (isSubareaOrSchoolClause(clause)) continue;
    const clauseDate = resolveDgpaClauseDate(clause, pageDate);
    if (clauseDate !== targetStr) continue;
    if (isTwseClosingDgpaClause(clause)) {
      return {
        ok: true,
        isClosed: true,
        pageDate,
        updateTime,
        matchedClause: clause,
        taipeiClauses,
        reason: `天然災害停止上班（臺北市：${clause}）`,
      };
    }
  }

  return {
    ok: true,
    isClosed: false,
    pageDate,
    updateTime,
    matchedClause: "",
    taipeiClauses,
    reason: "臺北市未達天然災害全日或上午停班標準",
  };
}

/**
 * 檢查台北當日是否為 TWSE 開盤日（供每日 4 組 cron 做前置防禦性攔截）。
 * 依序檢查：週末 -> TWSE_EXTRA_CLOSED_DATES -> TWSE RWD ZH 行事曆 -> 人事行政總處臺北市停班公告。
 * 網路或外部來源異常時採 fail-open，交由各 repo 的 GitHub Actions 守衛做最終權威判定。
 */
export async function checkTwseTradingDay({
  now = new Date(),
  env = {},
  fetchImpl = fetch,
} = {}) {
  const { dateStr, year, dayOfWeek, isWeekend } = getTaipeiDateInfo(now);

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

  let calendarResult = null;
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
      calendarResult = {
        isTradingDay: true,
        targetDate: dateStr,
        reason: "TWSE 行事曆無資料，採 fail-open 交由 GitHub Actions 檢核",
        source: "fallback_fail_open",
      };
    } else {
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

      calendarResult = {
        isTradingDay: true,
        targetDate: dateStr,
        reason: "正常交易日",
        source: "twse_rwd_zh",
      };
    }
  } catch (err) {
    console.warn(
      `⚠️ [twse-cron-dispatcher] TWSE 行事曆查詢失敗 (${err?.message || err})，採 fail-open 交由 GitHub Actions 檢核。`
    );
    calendarResult = {
      isTradingDay: true,
      targetDate: dateStr,
      reason: "TWSE 行事曆查詢失敗，採 fail-open 交由 GitHub Actions 檢核",
      source: "fallback_fail_open",
    };
  }

  if (isDgpaEnabled(env)) {
    try {
      const dgpaInit = {
        headers: {
          "User-Agent": "twse-cron-dispatcher-worker/1.0",
          Accept: "text/html, application/xhtml+xml, */*",
        },
      };
      if (
        typeof AbortSignal !== "undefined" &&
        typeof AbortSignal.timeout === "function"
      ) {
        dgpaInit.signal = AbortSignal.timeout(10000);
      }
      const dgpaResp = await fetchImpl(DGPA_NDS_URL, dgpaInit);
      if (!dgpaResp.ok) {
        throw new Error(`HTTP ${dgpaResp.status}`);
      }
      const htmlText =
        typeof dgpaResp.arrayBuffer === "function"
          ? new TextDecoder("utf-8").decode(await dgpaResp.arrayBuffer())
          : await dgpaResp.text();
      const parsed = parseDgpaTaipeiWorkSuspension(htmlText, dateStr);
      if (!parsed.ok) {
        console.warn(
          `⚠️ [twse-cron-dispatcher] 人事行政總處停班停課頁面解析失敗 (${parsed.reason})，採 fail-open。`
        );
      } else if (parsed.isClosed) {
        const matched = parsed.matchedClause.replace(/。+$/, "");
        return {
          isTradingDay: false,
          targetDate: dateStr,
          dateStr,
          weekday: dayOfWeek,
          holidayName: "天然災害停止上班（臺北市）",
          reason: `臨時休市（人事行政總處公告臺北市：${matched}）`,
          source: "dgpa_nds",
        };
      }
    } catch (err) {
      console.warn(
        `⚠️ [twse-cron-dispatcher] 人事行政總處停班停課查詢失敗 (${err?.message || err})，採 fail-open。`
      );
    }
  }

  return calendarResult;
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
