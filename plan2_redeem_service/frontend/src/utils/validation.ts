const COMMON_EMAIL_DOMAIN_TYPOS: Record<string, string> = {
  // gmail.com
  "gamil.com": "gmail.com",
  "gmial.com": "gmail.com",
  "gnail.com": "gmail.com",
  "gmal.com": "gmail.com",
  "gmali.com": "gmail.com",
  "gmaill.com": "gmail.com",
  "gmaik.com": "gmail.com",
  "gmil.com": "gmail.com",
  "gimail.com": "gmail.com",
  "gmail.con": "gmail.com",
  "gmail.co": "gmail.com",
  "gmail.cm": "gmail.com",
  "gmail.cmo": "gmail.com",
  "gmail.om": "gmail.com",
  "gmail.comm": "gmail.com",
  "gmail.cn": "gmail.com",
  "gmail.com.cn": "gmail.com",
  "gmai.com": "gmail.com",
  "googlemail.con": "gmail.com",
  "googlemal.com": "gmail.com",
  // qq.com
  "qq.con": "qq.com",
  "qq.cm": "qq.com",
  "qq.cmo": "qq.com",
  "qq.om": "qq.com",
  "qq.comm": "qq.com",
  "qq.cn": "qq.com",
  "qq.com.cn": "qq.com",
  "qqq.com": "qq.com",
  "q.com": "qq.com",
  // 163.com
  "163.con": "163.com",
  "163.cm": "163.com",
  "163.cmo": "163.com",
  "163.om": "163.com",
  "163.comm": "163.com",
  "163.cn": "163.com",
  "163.com.cn": "163.com",
  "136.com": "163.com",
  // outlook.com
  "outlok.com": "outlook.com",
  "outllok.com": "outlook.com",
  "outloook.com": "outlook.com",
  "otlook.com": "outlook.com",
  "outlook.con": "outlook.com",
  "outlook.cm": "outlook.com",
  "outlook.cmo": "outlook.com",
  "outlook.om": "outlook.com",
  "outlook.comm": "outlook.com",
  "outlook.cn": "outlook.com",
  // hotmail.com
  "hotmai.com": "hotmail.com",
  "hotmal.com": "hotmail.com",
  "hotmial.com": "hotmail.com",
  "hotamil.com": "hotmail.com",
  "hotmaill.com": "hotmail.com",
  "hotmail.con": "hotmail.com",
  "hotmail.cm": "hotmail.com",
  "hotmail.cmo": "hotmail.com",
  "hotmail.om": "hotmail.com",
  // icloud.com
  "iclod.com": "icloud.com",
  "icoud.com": "icloud.com",
  "icluod.com": "icloud.com",
  "icould.com": "icloud.com",
  "icloud.con": "icloud.com",
  "icloud.cm": "icloud.com",
  "icloud.cmo": "icloud.com",
  "icloud.cn": "icloud.com",
  // yahoo.com
  "yaho.com": "yahoo.com",
  "yahooo.com": "yahoo.com",
  "yhoo.com": "yahoo.com",
  "yaoo.com": "yahoo.com",
  "yahoo.con": "yahoo.com",
  "yahoo.cm": "yahoo.com",
  "yahoo.cmo": "yahoo.com",
  // foxmail.com
  "foxmai.com": "foxmail.com",
  "foxmal.com": "foxmail.com",
  "foxmial.com": "foxmail.com",
  "foxmaill.com": "foxmail.com",
  "foxmail.con": "foxmail.com",
  "foxmail.cm": "foxmail.com",
  "foxmail.cmo": "foxmail.com",
  "foxmail.cn": "foxmail.com",
};

const LOCAL_PART_PATTERN = /^[A-Za-z0-9](?:[A-Za-z0-9._%+-]{0,62}[A-Za-z0-9])?$/;
const DOMAIN_PATTERN =
  /^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9](?:[A-Za-z0-9-]{0,57}[A-Za-z0-9])?)$/;
const ZERO_WIDTH_PATTERN = /[\u200B-\u200D\uFEFF]/g;
const FULLWIDTH_ASCII_PATTERN = /[\uFF01-\uFF5E]/g;
const UNICODE_DASH_PATTERN = /[\u2010-\u2015\u2212\uFE58\uFE63\uFF0D]/g;
const REDEEM_CODE_EDGE_PUNCT_PATTERN =
  /^[\s\u3000.,;:!?'"`~()[\]{}<>《》【】（）「」『』、。，；：！？·—…/\\|]+|[\s\u3000.,;:!?'"`~()[\]{}<>《》【】（）「」『』、。，；：！？·—…/\\|]+$/g;
const DATE_TOKEN_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
const EMBEDDED_EMAIL_PATTERN =
  /[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9](?:[A-Za-z0-9-]{0,57}[A-Za-z0-9])?)/g;

export const NON_GOOGLE_CONSUMER_EMAIL_DOMAINS = new Set([
  "qq.com",
  "foxmail.com",
  "163.com",
  "126.com",
  "yeah.net",
  "sina.com",
  "sina.cn",
  "sohu.com",
  "aliyun.com",
  "139.com",
  "189.cn",
  "wo.cn",
  "outlook.com",
  "hotmail.com",
  "live.com",
  "msn.com",
  "icloud.com",
  "me.com",
  "mac.com",
  "yahoo.com",
  "yahoo.co.jp",
  "proton.me",
  "protonmail.com",
  "yandex.com",
  "yandex.ru",
  "gmx.com",
  "aol.com",
  "mail.com",
  "zoho.com",
  "fastmail.com",
]);

const GOOGLE_CONSUMER_EMAIL_DOMAINS = new Set(["gmail.com", "googlemail.com"]);

function toHalfWidthAscii(raw: string): string {
  return raw
    .replace(ZERO_WIDTH_PATTERN, "")
    .replace(/\u3000/g, " ")
    .replace(FULLWIDTH_ASCII_PATTERN, (char) => String.fromCharCode(char.charCodeAt(0) - 0xfee0));
}

export function normalizeRedeemCode(raw: string): string {
  const halfWidth = toHalfWidthAscii(raw || "").replace(UNICODE_DASH_PATTERN, "-");
  const stripped = halfWidth.replace(REDEEM_CODE_EDGE_PUNCT_PATTERN, "");
  return stripped.replace(/\s+/g, "").toUpperCase();
}

export function normalizeEmailInput(raw: string): string {
  return toHalfWidthAscii(raw || "")
    .replace(/。/g, ".")
    .trim()
    .toLowerCase();
}

export function extractEmailFromText(raw: string): string | null {
  if (!raw || !raw.trim()) return null;
  const prepared = toHalfWidthAscii(raw).replace(/。/g, ".");
  const matches = prepared.match(EMBEDDED_EMAIL_PATTERN);
  if (!matches) return null;

  for (const matched of matches) {
    const candidate = matched.toLowerCase();
    const checked = validateGmailInput(candidate);
    const resolved = checked.valid ? checked.normalized : checked.suggestion || null;
    if (!resolved) continue;
    if (raw.trim().toLowerCase() === resolved) {
      return null;
    }
    return resolved;
  }
  return null;
}

function extractEmailDomain(email: string): string {
  const normalized = normalizeEmailInput(email);
  const parts = normalized.split("@");
  if (parts.length !== 2 || !parts[1]) return "";
  return parts[1].toLowerCase();
}

export function isGoogleConsumerEmail(email: string): boolean {
  const domain = extractEmailDomain(email);
  return Boolean(domain) && GOOGLE_CONSUMER_EMAIL_DOMAINS.has(domain);
}

export function isNonGoogleConsumerEmail(email: string): boolean {
  const domain = extractEmailDomain(email);
  if (!domain) return false;
  if (NON_GOOGLE_CONSUMER_EMAIL_DOMAINS.has(domain)) {
    return true;
  }
  if (domain.endsWith(".qq.com") || domain.endsWith(".163.com") || domain.endsWith(".126.com")) {
    return true;
  }
  if (
    domain.startsWith("yahoo.") ||
    domain.startsWith("outlook.") ||
    domain.startsWith("hotmail.") ||
    domain.startsWith("live.")
  ) {
    return true;
  }
  return false;
}

export interface GmailValidationResult {
  valid: boolean;
  normalized: string;
  error?: string;
  suggestion?: string;
}

export function validateGmailInput(raw: string): GmailValidationResult {
  const trimmed = toHalfWidthAscii(raw || "")
    .replace(/。/g, ".")
    .trim();
  if (!trimmed) {
    return { valid: false, normalized: "", error: "请先填一下你的邮箱" };
  }
  if (/\s/.test(trimmed)) {
    return {
      valid: false,
      normalized: trimmed.replace(/\s+/g, ""),
      error: "邮箱里不能有空格，删掉空格再试",
    };
  }
  if (/[^\x20-\x7E]/.test(trimmed)) {
    return {
      valid: false,
      normalized: trimmed,
      error: "邮箱里有中文或全角符号，切回英文输入法重填一下",
    };
  }

  const parts = trimmed.split("@");
  if (parts.length !== 2 || !parts[0] || !parts[1]) {
    return {
      valid: false,
      normalized: trimmed,
      error: "邮箱格式不对，应该像 name@example.com 这样",
    };
  }

  const localPart = parts[0];
  const domainPart = parts[1].toLowerCase();
  const normalized = `${localPart}@${domainPart}`;

  if (normalized.length > 254) {
    return {
      valid: false,
      normalized,
      error: "邮箱地址太长了，请核对后再提交",
    };
  }
  if (localPart.includes("..")) {
    return {
      valid: false,
      normalized,
      error: "邮箱前面不能连着写两个点（..）",
    };
  }
  if (!LOCAL_PART_PATTERN.test(localPart)) {
    return {
      valid: false,
      normalized,
      error: "邮箱名字母或符号不太对，核对一下再提交",
    };
  }

  const suggestedDomain = COMMON_EMAIL_DOMAIN_TYPOS[domainPart];
  if (suggestedDomain) {
    return {
      valid: false,
      normalized,
      error: `后缀 @${domainPart} 好像拼错了，你是想填 @${suggestedDomain} 吗？`,
      suggestion: `${localPart}@${suggestedDomain}`,
    };
  }

  if (!DOMAIN_PATTERN.test(domainPart)) {
    return {
      valid: false,
      normalized,
      error: "邮箱域名格式不对，检查一下 @ 后面的内容",
    };
  }

  return { valid: true, normalized };
}

const REDEEM_CODE_PATTERN = /^(?=.*[A-Za-z0-9])[A-Za-z0-9_-]{4,64}$/;

export type RedeemInputResult =
  | { kind: "single"; code: string }
  | { kind: "multiple" }
  | { kind: "invalid" };

export function parseRedeemInput(rawInput: string): RedeemInputResult {
  const prepared = toHalfWidthAscii(rawInput || "").replace(UNICODE_DASH_PATTERN, "-");
  // Normalize only complete issued codes, before looking for links or labels.
  // Keep separators intact so a second code cannot hide a spaced first one.
  const codeLayout = /(?:^|[^A-Z0-9_-])([A-Z0-9]{2,12}(?:[ \t]*-[ \t]*[A-Z0-9]{4}){2})(?=$|[^A-Z0-9_-])/gi;
  const trimmed = prepared.trim().replace(codeLayout, (token) => token.replace(/[ \t]*-[ \t]*/g, "-"));
  if (!trimmed) {
    return { kind: "invalid" };
  }

  const candidates = new Set<string>();
  const add = (raw: string) => {
    const code = normalizeRedeemCode(raw);
    if (REDEEM_CODE_PATTERN.test(code) && !DATE_TOKEN_PATTERN.test(code)) {
      candidates.add(code);
    }
  };

  for (const match of trimmed.matchAll(/\/r\/([^\s/?#]+)/gi)) {
    add(match[1]);
  }

  for (const match of trimmed.matchAll(
    /(?:兑换码|提货码|卡密|激活码|券码|提取码|\bcode\b)\s*(?:[:=]|是)?\s*([A-Z0-9_-]+)/gi
  )) {
    add(match[1]);
  }

  // Issued codes can also appear without a label, in a mixed shop message.
  // Match complete tokens so part of a longer legacy code isn't a second candidate.
  for (const match of trimmed.matchAll(codeLayout)) {
    add(match[1]);
  }

  // Preserve standalone legacy codes and support spaces around dashes. Never
  // concatenate two clipboard lines or unrelated words into a new code.
  const standalone = trimmed
    .replace(REDEEM_CODE_EDGE_PUNCT_PATTERN, "")
    .replace(/[ \t]*-[ \t]*/g, "-");
  if (REDEEM_CODE_PATTERN.test(standalone)) {
    add(standalone);
  }

  if (candidates.size > 1) return { kind: "multiple" };
  const [code] = candidates;
  return code ? { kind: "single", code } : { kind: "invalid" };
}
