import NumberFlow, {
  NumberFlowGroup,
  useIsSupported,
  type Format,
} from "@number-flow/react";
import type { CSSProperties } from "react";

const TRANSFORM_TIMING = {
  duration: 460,
  easing: "cubic-bezier(0.22, 1, 0.36, 1)",
};

const SPIN_TIMING = {
  duration: 500,
  easing: "cubic-bezier(0.22, 1, 0.36, 1)",
};

const OPACITY_TIMING = {
  duration: 240,
  easing: "ease-out",
};

export interface RollingNumberProps {
  value: number | null | undefined;
  format?: Format;
  locales?: Intl.LocalesArgument;
  prefix?: string;
  suffix?: string;
  fallback?: string;
  className?: string;
  style?: CSSProperties;
  trend?: -1 | 0 | 1 | ((oldValue: number, value: number) => -1 | 0 | 1);
}

export function formatRollingFallback(
  value: number,
  format?: Format,
  locales: Intl.LocalesArgument = "en-US",
  prefix = "",
  suffix = ""
): string {
  const formatted = new Intl.NumberFormat(locales, format).format(value);
  return `${prefix}${formatted}${suffix}`;
}

export function RollingNumber({
  value,
  format,
  locales = "en-US",
  prefix,
  suffix,
  fallback = "-",
  className,
  style,
  trend,
}: RollingNumberProps) {
  const isSupported = useIsSupported();
  const combinedClass = className ? `rolling-number ${className}` : "rolling-number";

  if (value === null || value === undefined || !Number.isFinite(value)) {
    return (
      <span className={combinedClass} style={style}>
        {fallback}
      </span>
    );
  }

  if (typeof window === "undefined" || !isSupported) {
    return (
      <span className={combinedClass} style={style}>
        {formatRollingFallback(value, format, locales, prefix, suffix)}
      </span>
    );
  }

  return (
    <NumberFlow
      value={value}
      format={format}
      locales={locales}
      prefix={prefix}
      suffix={suffix}
      trend={trend}
      className={combinedClass}
      style={style}
      transformTiming={TRANSFORM_TIMING}
      spinTiming={SPIN_TIMING}
      opacityTiming={OPACITY_TIMING}
      respectMotionPreference
    />
  );
}

export { NumberFlowGroup as RollingNumberGroup };
