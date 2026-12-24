import { useEffect, useRef, useState, type ClipboardEvent, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { KeyRound, RefreshCw, ShieldCheck } from "lucide-react";
import { getPublicCode } from "../api/publicClient";
import { BuyerWallpaper, WallpaperMotionToggle } from "../components/BuyerWallpaper";
import { CastoriceIcon } from "../components/CastoriceIcon";
import { SELF_BRAND_NAME, SELF_BRAND_SHORT } from "../utils/brand";
import { useDocumentFavicon } from "../utils/favicon";
import { isImeComposing } from "../utils/ime";
import { clearRecentCodes, readRecentCodes } from "../utils/recentCodes";
import { parseRedeemInput, type RedeemInputResult } from "../utils/validation";
import { hasPendingWrite, stageRedeemLookup } from "./redeemRequests";
import "../styles/home.css";

function redeemInputError(result: Exclude<RedeemInputResult, { kind: "single" }>): string {
  return result.kind === "multiple"
    ? "找到多个兑换码，请只保留要查的那一个。"
    : "没识别到兑换码，请重新粘贴完整的提货链接或兑换码。";
}

function codeSuffix(code: string) {
  return code.slice(code.length >= 8 ? -4 : -2);
}

export function HomePage() {
  useDocumentFavicon("castorice");
  const [rawInput, setRawInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<"paste" | "lookup" | null>(null);
  const [recentCodes, setRecentCodes] = useState(readRecentCodes);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const mountedRef = useRef(true);
  const navigate = useNavigate();
  const busy = pending !== null;
  const hasInput = Boolean(rawInput.trim());

  const submitLabel = hasInput ? "立即查询" : "粘贴并查询";

  useEffect(() => {
    mountedRef.current = true;
    document.title = `${SELF_BRAND_NAME} — 兑换码提货与进度查询`;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const showError = (message: string) => {
    setPending(null);
    setError(message);
    inputRef.current?.focus();
  };

  const submitLookup = async (text: string, fromClipboard = false) => {
    const result = parseRedeemInput(text);
    if (result.kind !== "single") {
      // 自动读取时不回显无关的剪贴板内容，只在需要选码时保留原文。
      if (fromClipboard && result.kind === "multiple") setRawInput(text);
      showError(redeemInputError(result));
      return;
    }
    setPending("lookup");
    setError(null);
    const { code } = result;
    // 预取完成就跳转。慢请求交给详情页，避免在首页等候。
    const record = hasPendingWrite(code) ? null : await Promise.race([
      getPublicCode(code).catch(() => null),
      new Promise<null>((resolve) => window.setTimeout(() => resolve(null), 160)),
    ]);
    if (!mountedRef.current) return;
    navigate(`/r/${encodeURIComponent(code)}`, { state: stageRedeemLookup(record) });
  };

  const handleInputPaste = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    const text = event.clipboardData.getData("text/plain");
    if (!text.trim()) return;
    event.preventDefault();
    const result = parseRedeemInput(text);
    // 保留原始分行，方便删掉多余的码，避免把两行拼成一个码。
    setRawInput(result.kind === "single" ? result.code : text.trim());
    setError(result.kind === "single" ? null : redeemInputError(result));
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (hasInput) return submitLookup(rawInput);
    if (!navigator.clipboard?.readText) {
      showError("浏览器不支持自动粘贴，请在输入框中手动粘贴。");
      return;
    }

    setPending("paste");
    setError(null);
    let text: string;
    try {
      text = (await navigator.clipboard.readText()).trim();
    } catch {
      if (mountedRef.current) showError("无法读取剪贴板，请在输入框中手动粘贴。");
      return;
    }
    if (!mountedRef.current) return;
    if (!text) {
      showError("剪贴板是空的，请先复制兑换码或提货链接。");
      return;
    }
    await submitLookup(text, true);
  };

  return (
    <div className="pickup-home">
      <BuyerWallpaper variant="hero" />
      <div className="pickup-home__motion">
        <WallpaperMotionToggle surface="light" />
      </div>
      <main className="pickup-home__card" aria-labelledby="home-hero-heading">
        <div className="pickup-home__brand">
          <CastoriceIcon name="emblem" size={36} />
          {SELF_BRAND_SHORT}
        </div>
        <h1 id="home-hero-heading">自助提货与进度查询</h1>
        <p className="pickup-home__subtitle">
          粘贴发货消息即可，系统会自动提取兑换码。
        </p>

        <form onSubmit={handleSubmit} aria-busy={busy} noValidate>
          <label htmlFor="redeem-code-input">兑换码或提货链接</label>
          <div className="pickup-home__field">
            <textarea
              ref={inputRef}
              id="redeem-code-input"
              rows={2}
              enterKeyHint="go"
              autoComplete="off"
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              readOnly={busy}
              placeholder="可以直接粘贴客服发来的整条消息"
              aria-invalid={Boolean(error) || undefined}
              aria-describedby={error ? "redeem-code-error" : undefined}
              value={rawInput}
              onKeyDown={(event) => {
                if (event.key !== "Enter" || isImeComposing(event) || event.shiftKey) return;
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }}
              onPaste={busy ? undefined : handleInputPaste}
              onChange={(event) => {
                setRawInput(event.target.value);
                setError(null);
              }}
            />
            {rawInput && (
              <button
                type="button"
                className="pickup-home__reset"
                aria-label="清空输入"
                disabled={busy}
                onClick={() => {
                  setRawInput("");
                  setError(null);
                  inputRef.current?.focus();
                }}
              >
                <CastoriceIcon name="close" />
              </button>
            )}
          </div>
          {error && <p id="redeem-code-error" role="alert">{error}</p>}
          <button className="pickup-home__submit" type="submit" disabled={busy}>
            <CastoriceIcon name={hasInput ? "search" : "paste"} />
            {pending === "paste" ? "正在粘贴…" : pending === "lookup" ? "正在查询…" : submitLabel}
          </button>
        </form>

        {recentCodes.length > 0 && (
          <section className="pickup-home__recent" aria-label="最近查询的兑换码">
            <div className="pickup-home__recent-head">
              <h2>最近查询</h2>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  clearRecentCodes();
                  setRecentCodes([]);
                }}
              >
                清除记录
              </button>
            </div>
            <div className="pickup-home__codes">
              {recentCodes.map((code, index) => (
                <button
                  type="button"
                  key={code}
                  disabled={busy}
                  aria-label={`重新查询第 ${index + 1} 条记录，尾号 ${codeSuffix(code)}`}
                  onClick={() => void submitLookup(code)}
                >
                  •••• {codeSuffix(code)}
                  <CastoriceIcon name="arrow-right" size={14} />
                </button>
              ))}
            </div>
          </section>
        )}

        <ul className="pickup-home__trust" aria-label="服务特点">
          <li>
            <ShieldCheck size={14} aria-hidden="true" />
            <span>自助查进度、取账号</span>
          </li>
          <li>
            <KeyRound size={14} aria-hidden="true" />
            <span>自带 6 位验证码</span>
          </li>
          <li>
            <RefreshCw size={14} aria-hidden="true" />
            <span>实时看发货进度</span>
          </li>
        </ul>
      </main>
    </div>
  );
}
