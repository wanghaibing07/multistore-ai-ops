import { createContext, useCallback, useContext, type ReactNode } from "react";
import { Toaster, toast } from "sonner";
import "sonner/dist/styles.css";
import { CastoriceIcon } from "./CastoriceIcon";

export type ToastTone = "info" | "success" | "error";

interface ToastContextValue {
  pushToast: (message: string, tone?: ToastTone) => void;
}

const ToastContext = createContext<ToastContextValue>({
  pushToast: () => undefined,
});

function renderToastIcon(tone: ToastTone) {
  if (tone === "success") {
    return (
      <span className="porcelain-toast-badge porcelain-toast-badge--success" aria-hidden="true">
        <CastoriceIcon name="check" size={13} />
      </span>
    );
  }
  if (tone === "error") {
    return (
      <span className="porcelain-toast-badge porcelain-toast-badge--error" aria-hidden="true">
        <CastoriceIcon name="alert" size={13} />
      </span>
    );
  }
  return (
    <span className="porcelain-toast-badge porcelain-toast-badge--info" aria-hidden="true">
      <CastoriceIcon name="shield" size={13} />
    </span>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const pushToast = useCallback((message: string, tone: ToastTone = "info") => {
    const options = {
      duration: tone === "error" ? 4400 : 3200,
      icon: renderToastIcon(tone),
      className: `porcelain-toast porcelain-toast-${tone}`,
    };
    if (tone === "success") {
      toast.success(message, options);
      return;
    }
    if (tone === "error") {
      toast.error(message, options);
      return;
    }
    toast(message, options);
  }, []);

  return (
    <ToastContext.Provider value={{ pushToast }}>
      {children}
      <Toaster
        position="top-right"
        visibleToasts={4}
        closeButton
        gap={10}
        offset={18}
        className="porcelain-toaster"
        toastOptions={{
          className: "porcelain-toast",
        }}
      />
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  return useContext(ToastContext);
}
