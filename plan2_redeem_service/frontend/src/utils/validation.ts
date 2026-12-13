const GMAIL_DOMAIN_TYPOS = new Set([
  "gamil.com",
  "gmial.com",
  "gnail.com",
  "gmal.com",
  "gmali.com",
  "gmaill.com",
  "gmaik.com",
  "gmil.com",
  "gimail.com",
  "gmail.con",
  "gmail.co",
  "gmail.cm",
  "gmail.cmo",
  "gmail.om",
  "gmail.comm",
  "gmail.cn",
  "gmail.com.cn",
  "gmai.com",
  "googlemail.con",
  "googlemal.com",
]);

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

  if (GMAIL_DOMAIN_TYPOS.has(domainPart)) {
    return {
      valid: false,
      normalized,
      error: `后缀 @${domainPart} 好像拼错了`,
      suggestion: `${localPart}@gmail.com`,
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

export function extractRedeemCode(rawInput: string): string {
  const prepared = toHalfWidthAscii(rawInput || "").replace(UNICODE_DASH_PATTERN, "-");
  const trimmed = prepared.trim();
  if (!trimmed) {
    return "";
  }

  const urlMatch = trimmed.match(/\/r\/([^\s/?#]+)/i);
  if (urlMatch && urlMatch[1]) {
    const fromUrl = normalizeRedeemCode(urlMatch[1]);
    if (/^[A-Za-z0-9_-]{4,64}$/.test(fromUrl)) {
      return fromUrl;
    }
  }

  const labelMatch = trimmed.match(
    /(?:兑换码|提货码|卡密|激活码|券码|提取码|code)\s*(?:[:：=]|是)?\s*([A-Za-z0-9_-]{4,64})/i
  );
  if (labelMatch && labelMatch[1]) {
    const fromLabel = normalizeRedeemCode(labelMatch[1]);
    if (fromLabel && !DATE_TOKEN_PATTERN.test(fromLabel)) {
      return fromLabel;
    }
  }

  const cleaned = normalizeRedeemCode(trimmed);
  if (/^[A-Za-z0-9_-]{4,64}$/.test(cleaned) && !DATE_TOKEN_PATTERN.test(cleaned)) {
    return cleaned;
  }

  const tokenMatches = trimmed.matchAll(/[A-Za-z0-9]{2,12}-[A-Za-z0-9-]{4,48}/g);
  for (const match of tokenMatches) {
    const candidate = normalizeRedeemCode(match[0]);
    if (candidate && !DATE_TOKEN_PATTERN.test(candidate)) {
      return candidate;
    }
  }

  return cleaned;
}
