import { Command } from "cmdk";
import {
  ClipboardList,
  CornerDownLeft,
  LayoutDashboard,
  Package,
  Search,
  Settings,
  Ticket,
  TicketPlus,
  Users,
  Workflow,
  X,
  Zap,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { AdminOverviewResponse, AdminQuickFilter } from "../../types/api";
import { getSkuShortLabel } from "../../utils/format";
import { isImeComposing } from "../../utils/ime";
import type { AdminOrdersJumpTarget } from "./AdminOverviewPage";

export type AdminPaletteTab =
  | "overview"
  | "issue"
  | "orders"
  | "automation"
  | "agents"
  | "settings";

export interface AdminCommandPaletteProps {
  open: boolean;
  overview: AdminOverviewResponse;
  activeTab: AdminPaletteTab;
  counts: {
    manualAttention: number;
    automationAlert: number;
    settingsIssue: number;
  };
  onClose: () => void;
  onSwitchTab: (tab: AdminPaletteTab) => void;
  onJumpToOrders: (target?: AdminOrdersJumpTarget) => void;
  onSelectCode: (code: string) => void;
}

const PAGE_ENTRIES: Array<{
  id: AdminPaletteTab;
  label: string;
  hint: string;
  icon: ReactNode;
  keywords: string[];
}> = [
  {
    id: "overview",
    label: "经营概览",
    hint: "经营脉搏、紧急队列与库存总览",
    icon: <LayoutDashboard size={15} strokeWidth={1.85} aria-hidden="true" />,
    keywords: ["overview", "zonglan", "仪表盘", "余额", "经营", "概览"],
  },
  {
    id: "orders",
    label: "订单监控",
    hint: "筛选、批量处理与抽屉审核",
    icon: <ClipboardList size={15} strokeWidth={1.85} aria-hidden="true" />,
    keywords: ["orders", "codes", "dingdan", "兑换码", "对账", "订单"],
  },
  {
    id: "issue",
    label: "发兑换码",
    hint: "单发与批量制码",
    icon: <TicketPlus size={15} strokeWidth={1.85} aria-hidden="true" />,
    keywords: ["issue", "batch", "fama", "发码", "制码", "生成"],
  },
  {
    id: "automation",
    label: "渠道自动化",
    hint: "16688 与阿奇索自动补货监控",
    icon: <Workflow size={15} strokeWidth={1.85} aria-hidden="true" />,
    keywords: ["automation", "agiso", "16688", "自动补货", "渠道"],
  },
  {
    id: "agents",
    label: "代理分销",
    hint: "代理商、钱包流水与拿货价",
    icon: <Users size={15} strokeWidth={1.85} aria-hidden="true" />,
    keywords: ["agents", "daili", "分销", "代理", "充值"],
  },
  {
    id: "settings",
    label: "系统配置与价格",
    hint: "Canboso 梯队路由、上游巡检与 SKU 上限",
    icon: <Settings size={15} strokeWidth={1.85} aria-hidden="true" />,
    keywords: ["settings", "canboso", "dot", "价格", "换绑", "配置"],
  },
];

const QUICK_ENTRIES: Array<{
  key: AdminQuickFilter;
  label: string;
  hint: string;
  tone: "danger" | "warn" | "accent";
  keywords: string[];
}> = [
  {
    key: "overdue_24h",
    label: "筛选：超 24 小时未完成订单",
    hint: "优先排查长时间排队订单",
    tone: "danger",
    keywords: ["overdue", "24h", "超时", "排队"],
  },
  {
    key: "dot_timeout",
    label: "筛选：Dot 邮件超时订单",
    hint: "可一键切换 Canboso 极速直连",
    tone: "danger",
    keywords: ["dot", "timeout", "邮件", "超时", "canboso"],
  },
  {
    key: "stuck_purchasing",
    label: "筛选：下单卡住的订单",
    hint: "状态停留在 purchasing",
    tone: "warn",
    keywords: ["stuck", "purchasing", "卡死", "停滞"],
  },
  {
    key: "buyer_action",
    label: "筛选：等待买家处理订单",
    hint: "需买家关付款资料或发邀请",
    tone: "warn",
    keywords: ["buyer", "付款资料", "邀请", "买家"],
  },
  {
    key: "needs_review",
    label: "筛选：需人工处理的订单",
    hint: "异常停单或超价熔断",
    tone: "danger",
    keywords: ["review", "人工", "复核", "熔断"],
  },
  {
    key: "exclusive_vip",
    label: "筛选：独享整组订单",
    hint: "ultra_exclusive_admin 专线",
    tone: "accent",
    keywords: ["vip", "exclusive", "独享", "整组", "家庭组"],
  },
];

export function isLikelyVoucherCode(raw: string): boolean {
  const trimmed = raw.trim();
  if (!trimmed || trimmed.includes("@")) return false;
  return /^[A-Z0-9_-]{6,64}$/.test(trimmed.toUpperCase());
}

export function AdminCommandPalette({
  open,
  overview,
  activeTab,
  counts,
  onClose,
  onSwitchTab,
  onJumpToOrders,
  onSelectCode,
}: AdminCommandPaletteProps) {
  const [search, setSearch] = useState("");
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) {
      delete document.body.dataset.commandPaletteOpen;
      return;
    }
    setSearch("");
    document.body.dataset.commandPaletteOpen = "1";
    const focusTimer = window.setTimeout(() => inputRef.current?.focus(), 20);
    return () => {
      window.clearTimeout(focusTimer);
      delete document.body.dataset.commandPaletteOpen;
    };
  }, [open]);

  if (!open) return null;

  const trimmed = search.trim();
  const normalizedCode = trimmed.toUpperCase();
  const showDirectVoucher = isLikelyVoucherCode(trimmed);

  const skuCandidates = trimmed
    ? overview.skus
    : overview.skus.filter((sku) => !sku.is_available || sku.price_exceeded);

  const runAndClose = (action: () => void) => {
    onClose();
    action();
  };

  const getPageBadgeCount = (id: AdminPaletteTab): number => {
    if (id === "orders") return counts.manualAttention;
    if (id === "automation") return counts.automationAlert;
    if (id === "settings") return counts.settingsIssue;
    return 0;
  };

  return (
    <div
      className="porcelain-cmd-overlay"
      role="dialog"
      aria-modal="true"
      aria-label="全局命令与订单搜索"
      onClick={onClose}
    >
      <div
        className="porcelain-cmd-dialog"
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (isImeComposing(event)) {
            if (event.key === "Enter" || event.key === "Escape") {
              event.stopPropagation();
            }
            return;
          }
          if (event.key === "Escape") {
            event.preventDefault();
            onClose();
          }
        }}
      >
        <Command className="porcelain-cmd-root" loop label="全局命令与订单搜索">
          <div className="porcelain-cmd-header">
            <Search size={17} className="porcelain-cmd-search-icon" aria-hidden="true" />
            <Command.Input
              ref={inputRef}
              className="porcelain-cmd-input"
              value={search}
              onValueChange={setSearch}
              placeholder="搜兑换码、买家邮箱、商品名或跳转页面…"
            />
            {trimmed ? (
              <button
                type="button"
                className="porcelain-cmd-clear-btn"
                aria-label="清空搜索词"
                onClick={() => {
                  setSearch("");
                  inputRef.current?.focus();
                }}
              >
                <X size={13} aria-hidden="true" />
              </button>
            ) : null}
            <button
              type="button"
              className="porcelain-cmd-esc-btn"
              onClick={onClose}
              aria-label="关闭命令面板"
            >
              Esc
            </button>
          </div>

          <Command.List className="porcelain-cmd-list">
            <Command.Empty className="porcelain-cmd-empty">
              <span>没有匹配的快捷指令</span>
              {trimmed ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => runAndClose(() => onJumpToOrders({ q: trimmed }))}
                >
                  去订单列表搜索「{trimmed}」
                </button>
              ) : null}
            </Command.Empty>

            {trimmed ? (
              <Command.Group heading="直达订单" forceMount>
                {showDirectVoucher ? (
                  <Command.Item
                    value={`direct-code ${normalizedCode}`}
                    keywords={[trimmed, normalizedCode, "兑换码", "抽屉"]}
                    className="porcelain-cmd-item"
                    onSelect={() => runAndClose(() => onSelectCode(normalizedCode))}
                  >
                    <div className="porcelain-cmd-item-main">
                      <span className="porcelain-cmd-item-icon">
                        <Ticket size={15} strokeWidth={1.85} aria-hidden="true" />
                      </span>
                      <div className="porcelain-cmd-item-copy">
                        <span className="porcelain-cmd-item-label">
                          打开兑换码抽屉：<span className="mono">{normalizedCode}</span>
                        </span>
                        <span className="porcelain-cmd-item-hint">查看订单详情并处理发货</span>
                      </div>
                    </div>
                    <span className="porcelain-cmd-item-meta">
                      <span className="porcelain-cmd-badge porcelain-cmd-badge--accent">直达</span>
                      <span className="porcelain-cmd-enter-hint" aria-hidden="true">
                        <CornerDownLeft size={12} />
                      </span>
                    </span>
                  </Command.Item>
                ) : null}

                <Command.Item
                  value={`search-orders ${trimmed}`}
                  keywords={[trimmed, "搜索", "订单", "邮箱"]}
                  className="porcelain-cmd-item"
                  onSelect={() => runAndClose(() => onJumpToOrders({ q: trimmed }))}
                >
                  <div className="porcelain-cmd-item-main">
                    <span className="porcelain-cmd-item-icon">
                      <Search size={15} strokeWidth={1.85} aria-hidden="true" />
                    </span>
                    <div className="porcelain-cmd-item-copy">
                      <span className="porcelain-cmd-item-label">
                        在订单列表搜索「{trimmed}」
                      </span>
                      <span className="porcelain-cmd-item-hint">
                        按兑换码 / 买家邮箱 / 外部订单号检索
                      </span>
                    </div>
                  </div>
                  <span className="porcelain-cmd-item-meta">
                    <span className="porcelain-cmd-enter-hint" aria-hidden="true">
                      <CornerDownLeft size={12} />
                    </span>
                  </span>
                </Command.Item>
              </Command.Group>
            ) : null}

            <Command.Group heading="工作台页面">
              {PAGE_ENTRIES.map((entry) => {
                const badgeCount = getPageBadgeCount(entry.id);
                const isCurrent = activeTab === entry.id;
                return (
                  <Command.Item
                    key={entry.id}
                    value={`page ${entry.label} ${entry.hint}`}
                    keywords={entry.keywords}
                    className="porcelain-cmd-item"
                    onSelect={() => runAndClose(() => onSwitchTab(entry.id))}
                  >
                    <div className="porcelain-cmd-item-main">
                      <span className="porcelain-cmd-item-icon">
                        {entry.icon}
                      </span>
                      <div className="porcelain-cmd-item-copy">
                        <span className="porcelain-cmd-item-label">{entry.label}</span>
                        <span className="porcelain-cmd-item-hint">{entry.hint}</span>
                      </div>
                    </div>
                    <span className="porcelain-cmd-item-meta">
                      {badgeCount > 0 ? (
                        <span
                          className={`porcelain-cmd-badge tabular ${
                            entry.id === "orders"
                              ? "porcelain-cmd-badge--danger"
                              : "porcelain-cmd-badge--warn"
                          }`}
                        >
                          {badgeCount}
                        </span>
                      ) : null}
                      {isCurrent ? (
                        <span className="porcelain-cmd-badge porcelain-cmd-badge--muted">当前</span>
                      ) : null}
                      <span className="porcelain-cmd-enter-hint" aria-hidden="true">
                        <CornerDownLeft size={12} />
                      </span>
                    </span>
                  </Command.Item>
                );
              })}
            </Command.Group>

            <Command.Group heading="快捷异常筛选">
              {QUICK_ENTRIES.map((entry) => (
                <Command.Item
                  key={entry.key}
                  value={`quick ${entry.label} ${entry.hint} ${entry.key}`}
                  keywords={entry.keywords}
                  className="porcelain-cmd-item"
                  onSelect={() =>
                    runAndClose(() => onJumpToOrders({ quick_filter: entry.key }))
                  }
                >
                  <div className="porcelain-cmd-item-main">
                    <span className="porcelain-cmd-item-icon">
                      <Zap size={14} strokeWidth={1.85} aria-hidden="true" />
                    </span>
                    <div className="porcelain-cmd-item-copy">
                      <span className="porcelain-cmd-item-label">{entry.label}</span>
                      <span className="porcelain-cmd-item-hint">{entry.hint}</span>
                    </div>
                  </div>
                  <span className="porcelain-cmd-item-meta">
                    <span
                      className={`porcelain-cmd-dot porcelain-cmd-dot--${entry.tone}`}
                      aria-hidden="true"
                    />
                    <span className="porcelain-cmd-enter-hint" aria-hidden="true">
                      <CornerDownLeft size={12} />
                    </span>
                  </span>
                </Command.Item>
              ))}
            </Command.Group>

            {skuCandidates.length > 0 ? (
              <Command.Group heading={trimmed ? "匹配商品规格" : "异常商品规格"}>
                {skuCandidates.map((sku) => {
                  const shortLabel = getSkuShortLabel(sku.sku_key);
                  const statusBadge = sku.price_exceeded
                    ? { label: "超价停单", tone: "danger" as const }
                    : !sku.is_available
                    ? { label: "上游无货", tone: "warn" as const }
                    : { label: "正常", tone: "ok" as const };
                  return (
                    <Command.Item
                      key={sku.sku_key}
                      value={`sku ${shortLabel} ${sku.sku_key} ${sku.title} ${sku.goods_no || ""}`}
                      keywords={[
                        sku.sku_key,
                        sku.title,
                        shortLabel,
                        sku.goods_no || "",
                        "规格",
                        "sku",
                      ]}
                      className="porcelain-cmd-item"
                      onSelect={() =>
                        runAndClose(() => onJumpToOrders({ sku_key: sku.sku_key }))
                      }
                    >
                      <div className="porcelain-cmd-item-main">
                        <span className="porcelain-cmd-item-icon">
                          <Package size={14} strokeWidth={1.85} aria-hidden="true" />
                        </span>
                        <div className="porcelain-cmd-item-copy">
                          <span className="porcelain-cmd-item-label">
                            {shortLabel}
                            <span className="porcelain-cmd-sku-key mono"> {sku.sku_key}</span>
                          </span>
                          <span className="porcelain-cmd-item-hint">
                            {sku.price_exceeded
                              ? "超价停单 · 点此看相关订单"
                              : !sku.is_available
                              ? "上游无货 · 点此看相关订单"
                              : "按此规格筛选订单"}
                          </span>
                        </div>
                      </div>
                      <span className="porcelain-cmd-item-meta">
                        <span
                          className={`porcelain-cmd-badge porcelain-cmd-badge--${statusBadge.tone}`}
                        >
                          {statusBadge.label}
                        </span>
                        <span className="porcelain-cmd-enter-hint" aria-hidden="true">
                          <CornerDownLeft size={12} />
                        </span>
                      </span>
                    </Command.Item>
                  );
                })}
              </Command.Group>
            ) : null}
          </Command.List>

          <div className="porcelain-cmd-footer">
            <div className="porcelain-cmd-shortcuts">
              <span className="porcelain-cmd-shortcut-group">
                <kbd className="porcelain-cmd-kbd">↑</kbd>
                <kbd className="porcelain-cmd-kbd">↓</kbd>
                <span>切换</span>
              </span>
              <span className="porcelain-cmd-shortcut-group">
                <kbd className="porcelain-cmd-kbd">↵</kbd>
                <span>执行</span>
              </span>
              <span className="porcelain-cmd-shortcut-group">
                <kbd className="porcelain-cmd-kbd">Esc</kbd>
                <span>关闭</span>
              </span>
            </div>
            <span className="porcelain-cmd-footer-note">支持兑换码直达抽屉</span>
          </div>
        </Command>
      </div>
    </div>
  );
}
