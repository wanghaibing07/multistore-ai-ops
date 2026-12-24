import { useId, type ReactNode } from "react";
import { AlertCircle, AlertTriangle, Loader2, ShieldAlert, X } from "lucide-react";
import { useNativeDialog } from "./useNativeDialog";

interface ConfirmDialogProps {
  open: boolean;
  title: string;
  confirmLabel: string;
  cancelLabel?: string;
  confirmVariant?: "primary" | "danger";
  busy?: boolean;
  confirmDisabled?: boolean;
  errorMessage?: string | null;
  onConfirm: () => void;
  onClose: () => void;
  children: ReactNode;
}

export function ConfirmDialog({
  open,
  title,
  confirmLabel,
  cancelLabel = "取消",
  confirmVariant = "primary",
  busy = false,
  confirmDisabled = false,
  errorMessage = null,
  onConfirm,
  onClose,
  children,
}: ConfirmDialogProps) {
  const titleId = useId();
  const { dialogRef, handlePointerDown, handleClick, requestClose } = useNativeDialog({
    open,
    busy,
    onClose,
  });

  return (
    <dialog
      ref={dialogRef}
      className="native-dialog"
      aria-labelledby={titleId}
      onPointerDown={handlePointerDown}
      onClick={handleClick}
    >
      <div className="dialog-body">
        <div className="dialog-header">
          <div className="dialog-title-row">
            <span
              className={`dialog-title-icon ${
                confirmVariant === "danger" ? "is-danger" : "is-info"
              }`}
              aria-hidden="true"
            >
              {confirmVariant === "danger" ? (
                <AlertTriangle size={16} strokeWidth={2.2} />
              ) : (
                <ShieldAlert size={16} strokeWidth={2.2} />
              )}
            </span>
            <h3 id={titleId} className="dialog-title">
              {title}
            </h3>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-icon dialog-close-btn"
            aria-label="关闭弹窗"
            disabled={busy}
            onClick={requestClose}
          >
            <X size={17} />
          </button>
        </div>

        <div className="dialog-content stack-sm">{children}</div>

        {errorMessage && (
          <div className="dialog-inline-error" role="alert">
            <AlertCircle size={15} style={{ flex: "0 0 auto" }} />
            <span>{errorMessage}</span>
          </div>
        )}

        <div className="dialog-actions">
          <button
            type="button"
            className="btn btn-secondary"
            autoFocus
            disabled={busy}
            onClick={requestClose}
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            className={`btn ${confirmVariant === "danger" ? "btn-danger-solid" : "btn-primary"} ${
              busy ? "is-loading" : ""
            }`}
            disabled={busy || confirmDisabled}
            aria-busy={busy}
            onClick={onConfirm}
          >
            {busy ? (
              <>
                <Loader2 size={15} className="spin" />
                <span>处理中...</span>
              </>
            ) : (
              <span>{confirmLabel}</span>
            )}
          </button>
        </div>
      </div>
    </dialog>
  );
}
