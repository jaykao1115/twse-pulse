/**
 * Cloudflare Worker Cron Trigger — 準點觸發台股 4 大專案排程（4 組 Cron Triggers，符合 Workers Free 上限 5 組）
 *
 * 透過 GitHub REST API `workflow_dispatch` 觸發（約 3 秒內啟動，完全避開 GitHub Actions `schedule` 排隊延遲）：
 * - 41,48 23 * * SUN-THU (UTC) = 週一～週五 07:41 TST → twse-premarket-brief；07:48 TST → twse-pulse (premarket)
 * - 41,48 9 * * MON-FRI  (UTC) = 週一～週五 17:41 TST → twse-postmarket-brief；17:48 TST → twse-pulse (postmarket)
 * - 8 10 * * MON-FRI     (UTC) = 週一～週五 18:08 TST → twse-daytrade-dashboard (sync-pulse-watchlist)
 * - 35 21 * * FRI        (UTC) = 週六 05:35 TST → twse-postmarket-brief (weekly-review，台指期週五夜盤收盤後)
 *
 * 注意：Cloudflare Cron Triggers 使用 Quartz 星期語法（SUN..SAT 或 1=SUN..7=SAT），非 POSIX 0-6。
 *
 * 必要 Secret（於 Cloudflare Workers 設定）：
 * - GITHUB_PAT: Fine-grained Personal Access Token，授予上述 4 個 repo 的 Actions: Read and write 權限
 *
 * 選用 Secret（派發異常告警）：
 * - TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID: 缺少 PAT、未知 cron 或 GitHub API 派發失敗時主動推播告警
 */

export const WORKER_VERSION = "2.0.0";

const PREMARKET_TARGET = {
  repo: "jaykao1115/twse-premarket-brief",
  workflow: "daily-premarket.yml",
  ref: "main",
  inputs: { skip_if_exists: "true" },
};

const POSTMARKET_TARGET = {
  repo: "jaykao1115/twse-postmarket-brief",
  workflow: "daily-postmarket.yml",
  ref: "main",
  inputs: { skip_if_exists: "true" },
};

const PULSE_PREMARKET_TARGET = {
  repo: "jaykao1115/twse-pulse",
  workflow: "daily-pulse-sync.yml",
  ref: "main",
  inputs: { session: "premarket", dry_run: "false", skip_if_exists: "true" },
};

const PULSE_POSTMARKET_TARGET = {
  repo: "jaykao1115/twse-pulse",
  workflow: "daily-pulse-sync.yml",
  ref: "main",
  inputs: { session: "postmarket", dry_run: "false", skip_if_exists: "true" },
};

const DAYTRADE_DASHBOARD_TARGET = {
  repo: "jaykao1115/twse-daytrade-dashboard",
  workflow: "sync-pulse-watchlist.yml",
  ref: "main",
  inputs: { skip_if_exists: "true" },
};

const WEEKLY_REVIEW_TARGET = {
  repo: "jaykao1115/twse-postmarket-brief",
  workflow: "weekly-review.yml",
  ref: "main",
  inputs: { mode: "propose", skip_if_exists: "true" },
};

// 現行 4 組 Cloudflare Cron Triggers（與 wrangler.toml 一致，<= Workers Free 5 組帳號上限）
export const ACTIVE_SCHEDULES_UTC = [
  "41,48 23 * * SUN-THU",
  "41,48 9 * * MON-FRI",
  "8 10 * * MON-FRI",
  "35 21 * * FRI",
];

// 合併觸發器：依 effectiveNow 的 UTC 時/分精準路由至對應目標（允許 -1～+3 分鐘漂移容錯）
export const CONSOLIDATED_DISPATCH_MAP = {
  "41,48 23 * * SUN-THU": {
    utcHour: 23,
    slots: [
      { minute: 41, targets: [PREMARKET_TARGET] },
      { minute: 48, targets: [PULSE_PREMARKET_TARGET] },
    ],
  },
  "41,48 9 * * MON-FRI": {
    utcHour: 9,
    slots: [
      { minute: 41, targets: [POSTMARKET_TARGET] },
      { minute: 48, targets: [PULSE_POSTMARKET_TARGET] },
    ],
  },
};

// 單一時間點對照表（含現行單點觸發器 + 舊版單分鐘觸發器向下相容）
export const DISPATCH_MAP = {
  // 週一～週五 07:41 TST（舊版單點相容）
  "41 23 * * SUN-THU": [PREMARKET_TARGET],
  // 週一～週五 06:30 TST（舊版單點相容）
  "30 22 * * SUN-THU": [PREMARKET_TARGET],
  // 週一～週五 17:41 TST（舊版單點相容）
  "41 9 * * MON-FRI": [POSTMARKET_TARGET],
  // 週一～週五 07:48 TST（舊版單點相容）
  "48 23 * * SUN-THU": [PULSE_PREMARKET_TARGET],
  // 週一～週五 17:48 TST（舊版單點相容）
  "48 9 * * MON-FRI": [PULSE_POSTMARKET_TARGET],
  // 週一～週五 18:08 TST（TWSE Pulse 盤後完成後同步當沖潛力股清單）
  "8 10 * * MON-FRI": [DAYTRADE_DASHBOARD_TARGET],
  // 週六 05:35 TST（UTC 週五 21:35，台指期週五夜盤收盤後執行每週策略檢討與模型優化提案）
  "35 21 * * FRI": [WEEKLY_REVIEW_TARGET],
};

export const TARGETS_SUMMARY = [
  {
    cron_utc: "41,48 23 * * SUN-THU",
    slot_utc: "23:41",
    slot_tst: "07:41 Mon-Fri",
    repo: PREMARKET_TARGET.repo,
    workflow: PREMARKET_TARGET.workflow,
    inputs: PREMARKET_TARGET.inputs,
  },
  {
    cron_utc: "41,48 23 * * SUN-THU",
    slot_utc: "23:48",
    slot_tst: "07:48 Mon-Fri",
    repo: PULSE_PREMARKET_TARGET.repo,
    workflow: PULSE_PREMARKET_TARGET.workflow,
    inputs: PULSE_PREMARKET_TARGET.inputs,
  },
  {
    cron_utc: "41,48 9 * * MON-FRI",
    slot_utc: "09:41",
    slot_tst: "17:41 Mon-Fri",
    repo: POSTMARKET_TARGET.repo,
    workflow: POSTMARKET_TARGET.workflow,
    inputs: POSTMARKET_TARGET.inputs,
  },
  {
    cron_utc: "41,48 9 * * MON-FRI",
    slot_utc: "09:48",
    slot_tst: "17:48 Mon-Fri",
    repo: PULSE_POSTMARKET_TARGET.repo,
    workflow: PULSE_POSTMARKET_TARGET.workflow,
    inputs: PULSE_POSTMARKET_TARGET.inputs,
  },
  {
    cron_utc: "8 10 * * MON-FRI",
    slot_utc: "10:08",
    slot_tst: "18:08 Mon-Fri",
    repo: DAYTRADE_DASHBOARD_TARGET.repo,
    workflow: DAYTRADE_DASHBOARD_TARGET.workflow,
    inputs: DAYTRADE_DASHBOARD_TARGET.inputs,
  },
  {
    cron_utc: "35 21 * * FRI",
    slot_utc: "21:35",
    slot_tst: "05:35 Sat",
    repo: WEEKLY_REVIEW_TARGET.repo,
    workflow: WEEKLY_REVIEW_TARGET.workflow,
    inputs: WEEKLY_REVIEW_TARGET.inputs,
  },
];

const QUARTZ_DOW_ALIASES = {
  "1-5": "SUN-THU",
  "2-6": "MON-FRI",
  6: "FRI",
};

function stripLeadingZerosInField(field) {
  return field
    .split(",")
    .map((part) => (/^\d+$/.test(part) ? String(Number(part)) : part))
    .join(",");
}

/**
 * 正規化 controller.cron（去頭尾空白、壓縮多餘空白、轉大寫、正規化前導零與 Quartz 數字星期別名）。
 */
export function normalizeCron(rawCron) {
  const collapsed = String(rawCron ?? "")
    .trim()
    .replace(/\s+/g, " ")
    .toUpperCase();
  if (!collapsed) return "";
  const parts = collapsed.split(" ");
  if (parts.length !== 5) return collapsed;
  parts[0] = stripLeadingZerosInField(parts[0]);
  parts[1] = stripLeadingZerosInField(parts[1]);
  if (Object.prototype.hasOwnProperty.call(QUARTZ_DOW_ALIASES, parts[4])) {
    parts[4] = QUARTZ_DOW_ALIASES[parts[4]];
  }
  return parts.join(" ");
}

/**
 * 依正規化後的 cron 與排程觸發時間（UTC）解析應派發的目標工作流。
 */
export function resolveTargetsForCron(rawCron, effectiveNow = new Date()) {
  const normalizedCron = normalizeCron(rawCron);
  if (!normalizedCron) {
    return { normalizedCron, targets: [], reason: "unknown_cron" };
  }

  const consolidated = CONSOLIDATED_DISPATCH_MAP[normalizedCron];
  if (consolidated) {
    const dt =
      effectiveNow instanceof Date ? effectiveNow : new Date(effectiveNow);
    const utcHour = dt.getUTCHours();
    const utcMinute = dt.getUTCMinutes();
    if (utcHour !== consolidated.utcHour) {
      return {
        normalizedCron,
        targets: [],
        reason: "unmatched_time_slot",
      };
    }
    // 優先精準分鐘命中，其次允許 -1～+3 分鐘漂移容錯（41 與 48 間距 7 分鐘無重疊）
    for (const slot of consolidated.slots) {
      if (utcMinute === slot.minute) {
        return {
          normalizedCron,
          targets: slot.targets,
          matchedSlot: `${String(utcHour).padStart(2, "0")}:${String(slot.minute).padStart(2, "0")}Z`,
          reason: null,
        };
      }
    }
    for (const slot of consolidated.slots) {
      const diff = utcMinute - slot.minute;
      if (diff >= -1 && diff <= 3) {
        return {
          normalizedCron,
          targets: slot.targets,
          matchedSlot: `${String(utcHour).padStart(2, "0")}:${String(slot.minute).padStart(2, "0")}Z`,
          reason: null,
        };
      }
    }
    return {
      normalizedCron,
      targets: [],
      reason: "unmatched_time_slot",
    };
  }

  const directTargets = DISPATCH_MAP[normalizedCron];
  if (directTargets && directTargets.length > 0) {
    return { normalizedCron, targets: directTargets, reason: null };
  }
  return { normalizedCron, targets: [], reason: "unknown_cron" };
}

// 週排程（週六 05:35 TST）不以「今日是否開盤」攔截，改由 weekly-review.yml 檢查整週一至週五窗口
export const WEEKLY_CRONS = new Set(["35 21 * * FRI"]);

export function shouldCheckTradingDayForCron(cron) {
  return !WEEKLY_CRONS.has(normalizeCron(cron));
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

function defaultSleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isRetryableHttpStatus(status) {
  return status === 429 || (status >= 500 && status <= 599);
}

export async function sendTelegramAlert(env, message, fetchImpl = fetch) {
  const token = env?.TELEGRAM_BOT_TOKEN;
  const chatId = env?.TELEGRAM_CHAT_ID;
  if (!token || !chatId) {
    return { sent: false, reason: "not_configured" };
  }
  const url = `https://api.telegram.org/bot${token}/sendMessage`;
  const init = {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      chat_id: chatId,
      text: String(message).slice(0, 3900),
      disable_web_page_preview: true,
    }),
  };
  if (
    typeof AbortSignal !== "undefined" &&
    typeof AbortSignal.timeout === "function"
  ) {
    init.signal = AbortSignal.timeout(10000);
  }
  try {
    const resp = await fetchImpl(url, init);
    if (!resp.ok) {
      const body = typeof resp.text === "function" ? await resp.text() : "";
      console.error(
        JSON.stringify({
          level: "error",
          event: "telegram_alert_failed",
          status: resp.status,
          body: body.slice(0, 300),
        })
      );
      return { sent: false, status: resp.status };
    }
    return { sent: true, status: resp.status };
  } catch (err) {
    const rawErrMsg = err?.message || String(err);
    const errMsg = token ? rawErrMsg.split(token).join("[REDACTED]") : rawErrMsg;
    console.error(
      JSON.stringify({
        level: "error",
        event: "telegram_alert_exception",
        error: errMsg,
      })
    );
    return { sent: false, error: errMsg };
  }
}

export async function triggerWorkflow(
  env,
  target,
  fetchImpl = fetch,
  {
    maxAttempts = 3,
    baseDelayMs = 1000,
    timeoutMs = 10000,
    sleepImpl = defaultSleep,
  } = {}
) {
  const url = `https://api.github.com/repos/${target.repo}/actions/workflows/${target.workflow}/dispatches`;
  const attempts = Math.max(1, Number(maxAttempts) || 1);
  let lastError = null;

  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    const init = {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_PAT}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": `twse-cron-dispatcher-worker/${WORKER_VERSION}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        ref: target.ref || "main",
        inputs: target.inputs || {},
      }),
    };
    if (
      typeof AbortSignal !== "undefined" &&
      typeof AbortSignal.timeout === "function"
    ) {
      init.signal = AbortSignal.timeout(timeoutMs);
    }

    try {
      const resp = await fetchImpl(url, init);
      if (resp.ok) {
        return {
          repo: target.repo,
          workflow: target.workflow,
          status: resp.status,
          attempts: attempt,
        };
      }
      const errText = typeof resp.text === "function" ? await resp.text() : "";
      const err = new Error(
        `Dispatch failed for ${target.repo}/${target.workflow}: HTTP ${resp.status} ${errText}`.trim()
      );
      err.status = resp.status;
      if (!isRetryableHttpStatus(resp.status) || attempt >= attempts) {
        throw err;
      }
      lastError = err;
    } catch (err) {
      if (err?.status && !isRetryableHttpStatus(err.status)) {
        throw err;
      }
      lastError = err;
      if (attempt >= attempts) {
        throw err;
      }
    }

    const delayMs = baseDelayMs * Math.pow(2, attempt - 1);
    if (delayMs > 0) {
      await sleepImpl(delayMs);
    }
  }

  throw lastError || new Error(`Dispatch failed for ${target.repo}/${target.workflow}`);
}

export function resolveScheduledNow(controller, explicitNow) {
  if (explicitNow != null) {
    return explicitNow instanceof Date ? explicitNow : new Date(explicitNow);
  }
  const rawScheduledTime = controller?.scheduledTime;
  const normalizedScheduledTime =
    typeof rawScheduledTime === "string"
      ? rawScheduledTime.trim()
      : rawScheduledTime;
  if (normalizedScheduledTime != null && normalizedScheduledTime !== "") {
    const candidate =
      normalizedScheduledTime instanceof Date
        ? normalizedScheduledTime
        : new Date(
            typeof normalizedScheduledTime === "number"
              ? normalizedScheduledTime
              : Number.isFinite(Number(normalizedScheduledTime))
                ? Number(normalizedScheduledTime)
                : normalizedScheduledTime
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
  { now, fetchImpl = fetch, retryOptions = {} } = {}
) {
  const effectiveNow = resolveScheduledNow(controller, now);
  const rawCron = controller?.cron ?? "";
  const { normalizedCron, targets, matchedSlot, reason } = resolveTargetsForCron(
    rawCron,
    effectiveNow
  );

  if (!targets || targets.length === 0) {
    const errMsg = `No dispatch targets configured for cron="${rawCron}" (normalized="${normalizedCron}", utc="${effectiveNow.toISOString()}", reason="${reason || "unknown_cron"}")`;
    console.error(
      JSON.stringify({
        level: "error",
        event: "dispatch_fatal",
        reason: reason || "unknown_cron",
        raw_cron: rawCron,
        normalized_cron: normalizedCron,
        utc: effectiveNow.toISOString(),
        message: errMsg,
      })
    );
    await sendTelegramAlert(
      env,
      `⚠️ [twse-cron-dispatcher] 排程比對失敗\n${errMsg}`,
      fetchImpl
    );
    return {
      skipped: true,
      ok: false,
      fatal: true,
      reason: reason || "unknown_cron",
      cron: normalizedCron,
      error: errMsg,
      dispatched: [],
      failed: [],
    };
  }

  if (!env?.GITHUB_PAT) {
    const errMsg = `Missing GITHUB_PAT secret in Cloudflare Worker environment (cron="${normalizedCron}")`;
    console.error(
      JSON.stringify({
        level: "error",
        event: "dispatch_fatal",
        reason: "missing_pat",
        cron: normalizedCron,
        message: errMsg,
      })
    );
    await sendTelegramAlert(
      env,
      `🚨 [twse-cron-dispatcher] 缺少 GITHUB_PAT Secret\n${errMsg}`,
      fetchImpl
    );
    return {
      skipped: true,
      ok: false,
      fatal: true,
      reason: "missing_pat",
      cron: normalizedCron,
      error: errMsg,
      dispatched: [],
      failed: [],
    };
  }

  if (shouldCheckTradingDayForCron(normalizedCron)) {
    const check = await checkTwseTradingDay({
      now: effectiveNow,
      env,
      fetchImpl,
    });
    if (!check.isTradingDay) {
      console.log(
        `[SKIP] ${check.targetDate} 台股未開盤（${check.reason}，來源：${check.source}），略過 cron: ${normalizedCron}`
      );
      return {
        skipped: true,
        ok: true,
        fatal: false,
        cron: normalizedCron,
        check,
        dispatched: [],
        failed: [],
      };
    }
  }

  const results = await Promise.allSettled(
    targets.map((t) => triggerWorkflow(env, t, fetchImpl, retryOptions))
  );
  const dispatched = [];
  const failed = [];
  for (let i = 0; i < results.length; i += 1) {
    const r = results[i];
    const t = targets[i];
    if (r.status === "fulfilled") {
      console.log(
        `✅ Dispatched: ${r.value.repo}/${r.value.workflow} (HTTP ${r.value.status}, attempts=${r.value.attempts})`
      );
      dispatched.push(r.value);
    } else {
      const errMsg = r.reason?.message || String(r.reason);
      console.error(
        JSON.stringify({
          level: "error",
          event: "dispatch_failed",
          cron: normalizedCron,
          slot: matchedSlot || null,
          repo: t.repo,
          workflow: t.workflow,
          error: errMsg,
        })
      );
      failed.push({
        repo: t.repo,
        workflow: t.workflow,
        error: errMsg,
      });
    }
  }

  if (failed.length > 0) {
    const summary = failed
      .map((f) => `${f.repo}/${f.workflow}: ${f.error}`)
      .join("; ");
    await sendTelegramAlert(
      env,
      `🚨 [twse-cron-dispatcher] GitHub workflow_dispatch 派發失敗\nCron: ${normalizedCron}${matchedSlot ? ` (${matchedSlot})` : ""}\n${summary}`,
      fetchImpl
    );
    return {
      skipped: false,
      ok: false,
      fatal: true,
      reason: "dispatch_failed",
      cron: normalizedCron,
      matchedSlot: matchedSlot || null,
      error: summary,
      dispatched,
      failed,
    };
  }

  return {
    skipped: false,
    ok: true,
    fatal: false,
    cron: normalizedCron,
    matchedSlot: matchedSlot || null,
    dispatched,
    failed: [],
  };
}

export default {
  async scheduled(controller, env, ctx) {
    const work = (async () => {
      const result = await handleScheduled(controller, env);
      if (result.fatal) {
        throw new Error(
          result.error ||
            `twse-cron-dispatcher failed (${result.reason || "unknown"})`
        );
      }
      return result;
    })();
    if (ctx && typeof ctx.waitUntil === "function") {
      ctx.waitUntil(work);
    }
    return work;
  },

  async fetch(request, env) {
    return new Response(
      JSON.stringify(
        {
          service: "twse-cron-dispatcher",
          version: WORKER_VERSION,
          status: "ok",
          pat_configured: Boolean(env?.GITHUB_PAT),
          telegram_alert_configured: Boolean(
            env?.TELEGRAM_BOT_TOKEN && env?.TELEGRAM_CHAT_ID
          ),
          schedules_utc: ACTIVE_SCHEDULES_UTC,
          targets_summary: TARGETS_SUMMARY,
        },
        null,
        2
      ),
      { headers: { "Content-Type": "application/json; charset=utf-8" } }
    );
  },
};
