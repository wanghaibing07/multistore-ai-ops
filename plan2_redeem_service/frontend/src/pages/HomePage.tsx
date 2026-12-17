import { useEffect, useRef, useState, type ClipboardEvent, type FormEvent, type KeyboardEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { getPublicCode } from "../api/publicClient";
import { BuyerWallpaper, WallpaperMotionToggle } from "../components/BuyerWallpaper";
import { CastoriceIcon } from "../components/CastoriceIcon";
import { ChibiSticker } from "../components/ChibiSticker";
import { useToast } from "../components/ToastProvider";
import { SELF_BRAND_NAME, SELF_BRAND_SHORT } from "../utils/brand";
import { triggerButterflyBurst } from "../utils/butterflyEvents";
import { isImeComposing } from "../utils/ime";
import { clearRecentCodes, readRecentCodes } from "../utils/recentCodes";
import { parseRedeemInput, type RedeemInputResult } from "../utils/validation";
import { prefersReducedMotion, runRedeemViewTransition } from "../utils/viewTransition";
import { hasPendingWrite, stageRedeemLookup } from "./redeemRequests";

const SUPPORTED_BRAND_GROUPS = [
  {
    label: "AI 会员与 API",
    items: ["Google AI Ultra", "ChatGPT", "Codex API", "Claude API"],
  },
  {
    label: "创意工具与账号",
    items: ["Canva", "Adobe", "CapCut", "ElevenLabs", "Gmail"],
  },
] as const;

function redeemInputError(result: Exclude<RedeemInputResult, { kind: "single" }>): string {
  return result.kind === "multiple"
    ? "粘贴内容里有多个兑换码，请只保留要查的那一个。"
    : "没识别到兑换码。请粘贴整条提货链接，或只填兑换码。";
}

export function HomePage() {
  const [rawInput, setRawInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [inputFocused, setInputFocused] = useState(false);
  const [typingWiggle, setTypingWiggle] = useState(false);
  const [pasteDone, setPasteDone] = useState(false);
  const [bursting, setBursting] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [recentCodes, setRecentCodes] = useState<string[]>(() => readRecentCodes());

  const inputRef = useRef<HTMLInputElement | null>(null);
  const submitBtnRef = useRef<HTMLButtonElement | null>(null);
  const wiggleTimerRef = useRef<number | null>(null);
  const pasteTimerRef = useRef<number | null>(null);
  const submitTimerRef = useRef<number | null>(null);
  const mountedRef = useRef(true);
  const navigate = useNavigate();
  const { pushToast } = useToast();

  useEffect(() => {
    mountedRef.current = true;
    document.title = `${SELF_BRAND_NAME} — 兑换码提货与进度查询`;
    return () => {
      mountedRef.current = false;
      if (wiggleTimerRef.current !== null) window.clearTimeout(wiggleTimerRef.current);
      if (pasteTimerRef.current !== null) window.clearTimeout(pasteTimerRef.current);
      if (submitTimerRef.current !== null) window.clearTimeout(submitTimerRef.current);
    };
  }, []);

  const pulseTypingWiggle = () => {
    setTypingWiggle(true);
    if (wiggleTimerRef.current !== null) {
      window.clearTimeout(wiggleTimerRef.current);
    }
    wiggleTimerRef.current = window.setTimeout(() => {
      setTypingWiggle(false);
    }, 480);
  };

  const applyPastedText = (text: string, autoSubmit = false) => {
    const result = parseRedeemInput(text);
    // A single-line input can swallow line breaks. Interpret the original
    // clipboard first, and preserve separators if the buyer needs to edit it.
    setRawInput(result.kind === "single" ? result.code : text.trim().replace(/[\r\n]+/g, " "));
    setError(result.kind === "single" ? null : redeemInputError(result));
    pulseTypingWiggle();
    setPasteDone(true);
    if (pasteTimerRef.current !== null) {
      window.clearTimeout(pasteTimerRef.current);
    }
    pasteTimerRef.current = window.setTimeout(() => {
      setPasteDone(false);
    }, 1800);
    if (autoSubmit && result.kind === "single") {
      void submitLookup(result.code);
    } else {
      inputRef.current?.focus();
    }
  };

  const handleInputPaste = (event: ClipboardEvent<HTMLInputElement>) => {
    const text = event.clipboardData.getData("text/plain");
    if (!text.trim()) return;
    event.preventDefault();
    applyPastedText(text);
  };

  const handleQuickPaste = async (autoSubmit = false) => {
    if (!navigator.clipboard || typeof navigator.clipboard.readText !== "function") {
      inputRef.current?.focus();
      pushToast("当前环境不支持自动读取剪贴板，请长按输入框粘贴", "info");
      return;
    }
    try {
      const text = await navigator.clipboard.readText();
      const trimmed = text.trim();
      if (!trimmed) {
        inputRef.current?.focus();
        pushToast("剪贴板里还没有内容哦", "info");
        return;
      }
      applyPastedText(trimmed, autoSubmit);
    } catch {
      inputRef.current?.focus();
      pushToast("浏览器未授权读取剪贴板，请直接在输入框粘贴", "info");
    }
  };

  const submitLookup = async (overrideInput?: string) => {
    if (submitting) return;
    const result = parseRedeemInput(overrideInput ?? rawInput);
    if (result.kind !== "single") {
      setError(redeemInputError(result));
      inputRef.current?.focus();
      return;
    }
    const extracted = result.code;
    setError(null);
    const targetUrl = `/r/${encodeURIComponent(extracted)}`;
    const prefetch = hasPendingWrite(extracted) ? Promise.resolve(null) : getPublicCode(extracted).catch(() => null);

    if (prefersReducedMotion()) {
      setSubmitting(true);
      const prefetchedRecord = await Promise.race([
        prefetch,
        new Promise<null>((resolve) => window.setTimeout(() => resolve(null), 160)),
      ]);
      if (!mountedRef.current) return;
      runRedeemViewTransition(() => {
        navigate(targetUrl, {
          state: stageRedeemLookup(prefetchedRecord),
        });
      }, "forward");
      return;
    }

    setSubmitting(true);
    setBursting(true);
    triggerButterflyBurst(submitBtnRef.current);

    const burstLeadDelay = new Promise<void>((resolve) => {
      submitTimerRef.current = window.setTimeout(resolve, 220);
    });
    const prefetchPromise = Promise.race([
      prefetch,
      new Promise<null>((resolve) => window.setTimeout(() => resolve(null), 220)),
    ]);

    const [, prefetchedRecord] = await Promise.all([burstLeadDelay, prefetchPromise]);
    if (!mountedRef.current) return;

    runRedeemViewTransition(() => {
      navigate(targetUrl, {
        state: stageRedeemLookup(prefetchedRecord),
      });
    }, "forward");
  };

  const handleClearRecentCodes = () => {
    setRecentCodes([]);
    clearRecentCodes();
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void submitLookup();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== "Enter") return;
    if (isImeComposing(event)) {
      event.preventDefault();
    }
  };

  return (
    <div className="zzz-home">
      <BuyerWallpaper variant="hero" />

      <div className="zzz-shell">
        <header className="zzz-topbar">
          <Link to="/" className="zzz-brand">
            <img
              src="/assets/stickers/chibi-emblem.png"
              alt=""
              aria-hidden="true"
              className="zzz-brand-emblem"
            />
            <span className="zzz-brand-copy">
              <span className="zzz-brand-title">{SELF_BRAND_SHORT}</span>
              <span className="zzz-brand-sub">自助提货</span>
            </span>
          </Link>
          <WallpaperMotionToggle surface="light" />
        </header>

        <main className="zzz-stage">
          <div className="zzz-hero-stack">
            <section
              className="zzz-glass-card redeem-card-morph"
              aria-labelledby="home-hero-heading"
            >
              <ChibiSticker
                variant="peek"
                bubbleText="直接粘贴客服消息就能自动识别"
                wiggle={inputFocused || typingWiggle}
              />

              <div className="zzz-heading-block">
                <h1 id="home-hero-heading" className="zzz-hero-title">
                  {SELF_BRAND_NAME}
                </h1>
                <p className="zzz-hero-subhead">输入兑换码，提货或查进度</p>
                <div className="zzz-brand-groups" aria-label="支持兑换品类">
                  {SUPPORTED_BRAND_GROUPS.map((group) => (
                    <div key={group.label} className="zzz-brand-group-row">
                      <span className="zzz-brand-group-label">{group.label}</span>
                      <div className="zzz-brand-chip-list">
                        {group.items.map((item) => (
                          <span key={item} className="zzz-brand-chip">
                            {item}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <form onSubmit={handleSubmit} className="zzz-form" noValidate>
                <label htmlFor="redeem-code-input" className="zzz-field-label">
                  <CastoriceIcon name="voucher" size={17} />
                  <span>兑换码或提货链接</span>
                </label>

                <div className="zzz-input-row">
                  <div className="zzz-input-box">
                    <input
                      ref={inputRef}
                      id="redeem-code-input"
                      type="text"
                      enterKeyHint="go"
                      autoComplete="off"
                      spellCheck={false}
                      disabled={submitting}
                      placeholder="输入兑换码或粘贴客服发来的提货链接"
                      aria-invalid={Boolean(error) || undefined}
                      aria-describedby={error ? "redeem-code-error" : undefined}
                      className={`zzz-input mono ${error ? "is-error" : ""}`}
                      value={rawInput}
                      onFocus={() => setInputFocused(true)}
                      onBlur={() => setInputFocused(false)}
                      onKeyDown={handleKeyDown}
                      onPaste={handleInputPaste}
                      onChange={(event) => {
                        setRawInput(event.target.value);
                        if (error) setError(null);
                        pulseTypingWiggle();
                      }}
                    />
                    <button
                      type="button"
                      disabled={submitting}
                      className={`zzz-paste-btn ${pasteDone ? "is-pasted" : ""}`}
                      onClick={() => void handleQuickPaste(false)}
                      aria-label="一键粘贴剪贴板中的兑换码或链接"
                    >
                      <CastoriceIcon name={pasteDone ? "check" : "paste"} size={15} />
                      <span>{pasteDone ? "已粘贴" : "粘贴"}</span>
                    </button>
                  </div>

                  <div className="zzz-action-row">
                    <button
                      ref={submitBtnRef}
                      type="submit"
                      disabled={submitting}
                      className={`zzz-submit-btn ${bursting ? "is-bursting" : ""}`}
                    >
                      <span>查进度 / 去提货</span>
                      <CastoriceIcon name="arrow-right" size={18} />
                    </button>
                    <button
                      type="button"
                      disabled={submitting}
                      className="zzz-paste-go-btn"
                      onClick={() => void handleQuickPaste(true)}
                    >
                      <CastoriceIcon name="paste" size={16} />
                      <span>粘贴并查询</span>
                    </button>
                  </div>
                </div>

                {error ? (
                  <div id="redeem-code-error" className="zzz-field-error" role="alert">
                    {error}
                  </div>
                ) : null}
              </form>

              {recentCodes.length > 0 ? (
                <div className="zzz-recent-box" aria-label="最近查询的兑换码">
                  <div className="zzz-recent-head">
                    <span className="zzz-recent-title">最近查询</span>
                    <button
                      type="button"
                      className="zzz-recent-clear"
                      onClick={handleClearRecentCodes}
                    >
                      清除
                    </button>
                  </div>
                  <div className="zzz-recent-pills">
                    {recentCodes.map((code) => (
                      <button
                        key={code}
                        type="button"
                        className="zzz-recent-pill mono"
                        disabled={submitting}
                        onClick={() => {
                          setRawInput(code);
                          void submitLookup(code);
                        }}
                      >
                        <span>{code}</span>
                        <CastoriceIcon name="arrow-right" size={13} />
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}

              <p className="zzz-card-note">提货后收藏链接，随时查进度</p>
            </section>
          </div>
        </main>
      </div>
    </div>
  );
}
