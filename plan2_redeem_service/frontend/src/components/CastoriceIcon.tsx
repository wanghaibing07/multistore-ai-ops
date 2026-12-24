import type { CSSProperties } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Calendar,
  Check,
  ClipboardPaste,
  Clock,
  Copy,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  FileSpreadsheet,
  LayoutDashboard,
  LogOut,
  Mail,
  RefreshCw,
  RotateCcw,
  Search,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  Ticket,
  Users,
  Wallet,
  X,
  Zap,
  type LucideIcon,
} from "lucide-react";

export type CastoriceIconName =
  | "emblem"
  | "voucher"
  | "paste"
  | "copy"
  | "search"
  | "calendar"
  | "shield"
  | "terminal"
  | "zap"
  | "arrow-right"
  | "arrow-left"
  | "external"
  | "download"
  | "check"
  | "mail"
  | "alert"
  | "refresh"
  | "retry"
  | "close"
  | "eye"
  | "eye-off"
  | "chibi-peek"
  | "chibi-mail"
  | "chibi-shield"
  | "chibi-celebrate"
  | "chibi-check"
  | "chibi-wait"
  | "admin-brand"
  | "admin-overview"
  | "admin-craft"
  | "admin-ledger"
  | "admin-settings"
  | "admin-bye"
  | "admin-alert"
  | "admin-wait"
  | "admin-wallet"
  | "admin-happy";

const STICKER_SRC_MAP: Partial<Record<CastoriceIconName, string>> = {
  emblem: "/assets/stickers/chibi-emblem.png",
  "chibi-peek": "/assets/stickers/chibi-peek.png",
  "chibi-mail": "/assets/stickers/chibi-mail.png",
  "chibi-shield": "/assets/stickers/chibi-shield.png",
  "chibi-celebrate": "/assets/stickers/chibi-celebrate.png",
  "chibi-check": "/assets/stickers/chibi-check.png",
  "chibi-wait": "/assets/stickers/chibi-wait.png",
  "admin-brand": "/assets/stickers/admin-brand.png",
};

const VECTOR_ICON_MAP: Partial<Record<CastoriceIconName, LucideIcon>> = {
  voucher: Ticket,
  paste: ClipboardPaste,
  copy: Copy,
  search: Search,
  calendar: Calendar,
  shield: ShieldCheck,
  terminal: Terminal,
  zap: Zap,
  "arrow-right": ArrowRight,
  "arrow-left": ArrowLeft,
  external: ExternalLink,
  download: Download,
  check: Check,
  mail: Mail,
  alert: AlertTriangle,
  refresh: RefreshCw,
  retry: RotateCcw,
  close: X,
  eye: Eye,
  "eye-off": EyeOff,
  "admin-overview": LayoutDashboard,
  "admin-craft": Sparkles,
  "admin-ledger": FileSpreadsheet,
  "admin-settings": Settings,
  "admin-bye": LogOut,
  "admin-alert": AlertTriangle,
  "admin-wait": Clock,
  "admin-wallet": Wallet,
  "admin-happy": Users,
};

interface CastoriceIconProps {
  name: CastoriceIconName;
  size?: number;
  spin?: boolean;
  className?: string;
  style?: CSSProperties;
}

export function CastoriceIcon({
  name,
  size = 18,
  spin = false,
  className = "",
  style,
}: CastoriceIconProps) {
  const stickerSrc = STICKER_SRC_MAP[name];
  if (stickerSrc) {
    const classes = ["castorice-icon", spin ? "spin" : "", className]
      .filter(Boolean)
      .join(" ");
    return (
      <img
        src={stickerSrc}
        alt=""
        aria-hidden="true"
        width={size}
        height={size}
        decoding="async"
        draggable={false}
        className={classes}
        style={{ width: size, height: size, ...style }}
      />
    );
  }

  const VectorIcon = VECTOR_ICON_MAP[name] ?? SlidersHorizontal;
  const classes = ["castorice-icon", "castorice-icon--vector", spin ? "spin" : "", className]
    .filter(Boolean)
    .join(" ");
  return (
    <VectorIcon
      aria-hidden="true"
      size={size}
      strokeWidth={1.9}
      className={classes}
      style={style}
    />
  );
}
