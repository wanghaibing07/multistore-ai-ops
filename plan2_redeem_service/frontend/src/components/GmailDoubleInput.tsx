import { useId, useState, type ClipboardEvent } from "react";
import {
  extractEmailFromText,
  normalizeEmailInput,
  validateGmailInput,
} from "../utils/validation";
import { CastoriceIcon } from "./CastoriceIcon";

interface GmailDoubleInputProps {
  email: string;
  onEmailChange: (value: string) => void;
  confirmEmail?: string;
  onConfirmEmailChange?: (value: string) => void;
  primaryLabel?: string;
  confirmLabel?: string;
  warningText?: string;
  helperText?: string;
  placeholder?: string;
  disabled?: boolean;
  suppressValidBadge?: boolean;
}

export function GmailDoubleInput({
  email,
  onEmailChange,
  primaryLabel = "你的邮箱",
  warningText = "请仔细核对邮箱拼写，提交后系统将按所填邮箱自动发起开通。",
  helperText,
  placeholder = "例如 yourname@gmail.com",
  disabled = false,
  suppressValidBadge = false,
}: GmailDoubleInputProps) {
  const [touchedPrimary, setTouchedPrimary] = useState(false);
  const baseId = useId();
  const primaryId = `${baseId}-primary`;
  const helperId = `${baseId}-helper`;
  const primaryErrorId = `${baseId}-primary-error`;

  const check = validateGmailInput(email);
  const hasPrimary = email.trim().length > 0;
  const extractedEmail = hasPrimary && !check.valid ? extractEmailFromText(email) : null;
  const showPrimaryError =
    hasPrimary && !check.valid && (touchedPrimary || Boolean(check.suggestion) || Boolean(extractedEmail));
  const showValidState = check.valid && !suppressValidBadge;
  const describedBy = [helperText ? helperId : null, showPrimaryError ? primaryErrorId : null]
    .filter(Boolean)
    .join(" ");

  const handlePaste = (event: ClipboardEvent<HTMLInputElement>) => {
    const pasted = event.clipboardData?.getData("text");
    if (!pasted) return;
    const input = event.currentTarget;
    const replacesAll =
      (input.selectionStart ?? 0) === 0 && (input.selectionEnd ?? email.length) === email.length;
    if (!replacesAll && email.trim().length > 0) return;

    const normalized = normalizeEmailInput(pasted);
    if (normalized !== pasted && validateGmailInput(normalized).valid) {
      event.preventDefault();
      onEmailChange(normalized);
    }
  };

  const handleBlur = () => {
    setTouchedPrimary(true);
    if (!email) return;
    const normalized = normalizeEmailInput(email);
    if (normalized !== email && !/[\u4e00-\u9fff]/.test(normalized) && !/\s/.test(normalized)) {
      onEmailChange(normalized);
    }
  };

  return (
    <div className="stack">
      <div className="callout callout-warning callout-strong">
        <CastoriceIcon name="alert" size={19} className="callout-icon" />
        <div>{warningText}</div>
      </div>

      <div className="field-group">
        <label className="field-label" htmlFor={primaryId}>
          <span>{primaryLabel}</span>
        </label>
        {helperText ? (
          <p id={helperId} className="field-helper">
            {helperText}
          </p>
        ) : null}
        <input
          id={primaryId}
          type="text"
          inputMode="email"
          enterKeyHint="done"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          disabled={disabled}
          aria-invalid={showPrimaryError || undefined}
          aria-describedby={describedBy || undefined}
          className={`input mono ${
            showPrimaryError
              ? "input-error"
              : showValidState
              ? "input-success"
              : ""
          }`}
          placeholder={placeholder || undefined}
          value={email}
          onChange={(event) => onEmailChange(event.target.value)}
          onPaste={handlePaste}
          onBlur={handleBlur}
        />
        {showPrimaryError ? (
          <div id={primaryErrorId} className="field-error" role="alert">
            <CastoriceIcon name="alert" size={15} />
            <span>{check.error}</span>
            {check.suggestion ? (
              <button
                type="button"
                className="suggestion-chip"
                onClick={() => onEmailChange(check.suggestion || "")}
              >
                一键改成 {check.suggestion}
              </button>
            ) : extractedEmail ? (
              <button
                type="button"
                className="suggestion-chip"
                onClick={() => onEmailChange(extractedEmail)}
              >
                识别到邮箱 {extractedEmail}，点此一键填入
              </button>
            ) : null}
          </div>
        ) : null}
        {showValidState ? (
          <div className="field-ok">
            <CastoriceIcon name="check" size={15} />
            <span>格式没问题</span>
          </div>
        ) : null}
      </div>
    </div>
  );
}

export const GmailSingleInput = GmailDoubleInput;
