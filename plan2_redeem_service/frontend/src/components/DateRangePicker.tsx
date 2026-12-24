import {
  FloatingFocusManager,
  FloatingPortal,
  autoUpdate,
  flip,
  offset,
  shift,
  useClick,
  useDismiss,
  useFloating,
  useInteractions,
  useRole,
  useTransitionStyles,
} from "@floating-ui/react";
import { Calendar, X } from "lucide-react";
import { useMemo, useState } from "react";
import { DayPicker, type DateRange } from "react-day-picker";
import { zhCN } from "react-day-picker/locale";
import "react-day-picker/style.css";

export type DatePresetKey = "today" | "last_7" | "last_30" | "this_month" | "last_month";

export interface DatePresetOption {
  key: DatePresetKey;
  label: string;
}

export const DATE_PRESETS: DatePresetOption[] = [
  { key: "today", label: "今天" },
  { key: "last_7", label: "近 7 天" },
  { key: "last_30", label: "近 30 天" },
  { key: "this_month", label: "本月" },
  { key: "last_month", label: "上月" },
];

export function parseIsoDate(raw: string): Date | undefined {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw.trim());
  if (!match) return undefined;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const date = new Date(year, month - 1, day);
  if (
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day
  ) {
    return undefined;
  }
  return date;
}

export function formatIsoDate(date: Date | undefined): string {
  if (!date) return "";
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function resolveDatePreset(
  preset: DatePresetKey,
  now: Date = new Date()
): { start: string; end: string } {
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (preset === "today") {
    const iso = formatIsoDate(today);
    return { start: iso, end: iso };
  }
  if (preset === "last_7") {
    const from = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6);
    return { start: formatIsoDate(from), end: formatIsoDate(today) };
  }
  if (preset === "last_30") {
    const from = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 29);
    return { start: formatIsoDate(from), end: formatIsoDate(today) };
  }
  if (preset === "this_month") {
    const from = new Date(today.getFullYear(), today.getMonth(), 1);
    return { start: formatIsoDate(from), end: formatIsoDate(today) };
  }
  const from = new Date(today.getFullYear(), today.getMonth() - 1, 1);
  const to = new Date(today.getFullYear(), today.getMonth(), 0);
  return { start: formatIsoDate(from), end: formatIsoDate(to) };
}

export function getRangeDayCount(startDate: string, endDate: string): number | null {
  const start = parseIsoDate(startDate);
  const end = parseIsoDate(endDate);
  if (!start && !end) return null;
  if (start && !end) return 1;
  if (!start && end) return 1;
  if (!start || !end) return null;
  const diffMs = end.getTime() - start.getTime();
  if (diffMs < 0) return null;
  return Math.round(diffMs / 86_400_000) + 1;
}

export interface DateRangePickerProps {
  startDate: string;
  endDate: string;
  onChange: (next: { startDate: string; endDate: string }) => void;
  placeholder?: string;
  invalid?: boolean;
}

export function DateRangePicker({
  startDate,
  endDate,
  onChange,
  placeholder = "选择日期范围",
  invalid = false,
}: DateRangePickerProps) {
  const [open, setOpen] = useState(false);
  const parsedStart = useMemo(() => parseIsoDate(startDate), [startDate]);
  const parsedEnd = useMemo(() => parseIsoDate(endDate), [endDate]);
  const [visibleMonth, setVisibleMonth] = useState<Date>(() => parsedStart ?? parsedEnd ?? new Date());

  const selectedRange: DateRange | undefined = useMemo(() => {
    if (!parsedStart && !parsedEnd) return undefined;
    if (parsedStart && parsedEnd && parsedStart <= parsedEnd) {
      return { from: parsedStart, to: parsedEnd };
    }
    if (parsedStart && !parsedEnd) {
      return { from: parsedStart, to: undefined };
    }
    if (!parsedStart && parsedEnd) {
      return { from: parsedEnd, to: parsedEnd };
    }
    return { from: parsedStart, to: undefined };
  }, [parsedStart, parsedEnd]);

  const { refs, floatingStyles, context } = useFloating({
    open,
    onOpenChange: (nextOpen) => {
      if (nextOpen) {
        setVisibleMonth(parsedStart ?? parsedEnd ?? new Date());
      }
      setOpen(nextOpen);
    },
    placement: "bottom-end",
    whileElementsMounted: autoUpdate,
    middleware: [
      offset(8),
      flip({ padding: 12 }),
      shift({ padding: 12 }),
    ],
  });

  const click = useClick(context);
  const dismiss = useDismiss(context);
  const role = useRole(context, { role: "dialog" });

  const { getReferenceProps, getFloatingProps } = useInteractions([
    click,
    dismiss,
    role,
  ]);

  const { isMounted, styles: transitionStyles } = useTransitionStyles(context, {
    duration: { open: 170, close: 120 },
    initial: { opacity: 0, transform: "translateY(-6px) scale(0.98)" },
    open: { opacity: 1, transform: "translateY(0px) scale(1)" },
    close: { opacity: 0, transform: "translateY(-4px) scale(0.985)" },
  });

  const hasValue = Boolean(startDate || endDate);
  const dayCount = getRangeDayCount(startDate, endDate);

  const displayLabel = useMemo(() => {
    if (startDate && endDate) {
      return startDate === endDate ? startDate : `${startDate} → ${endDate}`;
    }
    if (startDate) return `${startDate} 起`;
    if (endDate) return `至 ${endDate}`;
    return placeholder;
  }, [startDate, endDate, placeholder]);

  const activePreset = useMemo<DatePresetKey | null>(() => {
    if (!startDate || !endDate) return null;
    for (const preset of DATE_PRESETS) {
      const resolved = resolveDatePreset(preset.key);
      if (resolved.start === startDate && resolved.end === endDate) {
        return preset.key;
      }
    }
    return null;
  }, [startDate, endDate]);

  const handleSelectRange = (nextRange: DateRange | undefined) => {
    if (!nextRange?.from) {
      onChange({ startDate: "", endDate: "" });
      return;
    }
    const nextStart = formatIsoDate(nextRange.from);
    const nextEnd = nextRange.to ? formatIsoDate(nextRange.to) : "";
    onChange({ startDate: nextStart, endDate: nextEnd });
  };

  const handleApplyPreset = (key: DatePresetKey) => {
    const resolved = resolveDatePreset(key);
    onChange({ startDate: resolved.start, endDate: resolved.end });
    const targetMonth = parseIsoDate(resolved.start);
    if (targetMonth) {
      setVisibleMonth(targetMonth);
    }
    setOpen(false);
  };

  const handleClear = () => {
    onChange({ startDate: "", endDate: "" });
  };

  return (
    <div className="date-range-field">
      <button
        ref={refs.setReference}
        type="button"
        className={`date-range-trigger ${hasValue ? "has-value" : ""} ${
          open ? "is-open" : ""
        } ${invalid ? "is-invalid" : ""}`}
        aria-label="选择订单日期范围"
        aria-expanded={open}
        aria-haspopup="dialog"
        {...getReferenceProps()}
      >
        <Calendar size={15} className="date-range-trigger-icon" aria-hidden="true" />
        <span className={`date-range-trigger-text ${hasValue ? "mono tabular" : ""}`}>
          {displayLabel}
        </span>
        {dayCount !== null && hasValue && !invalid ? (
          <span className="date-range-days-pill tabular">{dayCount}天</span>
        ) : null}
      </button>

      {hasValue ? (
        <button
          type="button"
          className="date-range-clear-btn"
          aria-label="清空日期范围"
          onClick={handleClear}
        >
          <X size={13} aria-hidden="true" />
        </button>
      ) : null}

      {isMounted ? (
        <FloatingPortal>
          <FloatingFocusManager context={context} modal={false}>
            <div
              ref={refs.setFloating}
              style={floatingStyles}
              className="date-range-popover-positioner"
              {...getFloatingProps()}
            >
              <div
                style={transitionStyles}
                className="date-range-popover"
                aria-label="订单日期范围日历"
              >
                <div className="date-range-popover-body">
                  <div className="date-range-presets" role="group" aria-label="快捷日期区间">
                    <div className="date-range-presets-title">快捷区间</div>
                    {DATE_PRESETS.map((preset) => (
                      <button
                        key={preset.key}
                        type="button"
                        className={`date-range-preset-btn ${
                          activePreset === preset.key ? "is-active" : ""
                        }`}
                        onClick={() => handleApplyPreset(preset.key)}
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>

                  <div className="date-range-calendar-pane">
                    <DayPicker
                      mode="range"
                      locale={zhCN}
                      animate
                      showOutsideDays
                      month={visibleMonth}
                      onMonthChange={setVisibleMonth}
                      selected={selectedRange}
                      onSelect={handleSelectRange}
                      weekStartsOn={1}
                    />
                  </div>
                </div>

                <div className="date-range-popover-footer">
                  <span className="date-range-footer-summary mono tabular">
                    {invalid
                      ? "开始日期不能晚于结束日期"
                      : startDate && endDate
                      ? `${startDate} 至 ${endDate}${dayCount ? ` · 共 ${dayCount} 天` : ""}`
                      : startDate
                      ? `已选开始 ${startDate}，请再点选结束日期`
                    : "点选起止日期或快捷区间"}
                  </span>
                  <div className="date-range-popover-actions">
                    {hasValue ? (
                      <button
                        type="button"
                        className="date-range-clear-link"
                        onClick={handleClear}
                      >
                        清空
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="date-range-done-btn"
                      onClick={() => setOpen(false)}
                    >
                      完成
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </FloatingFocusManager>
        </FloatingPortal>
      ) : null}
    </div>
  );
}
