import type { Tone } from "../utils/format";

export function ToneBadge({
  label,
  tone,
  pulse = false,
  shimmer = false,
  className,
}: {
  label: string;
  tone: Tone;
  pulse?: boolean;
  shimmer?: boolean;
  className?: string;
}) {
  const classes = [
    "badge",
    `badge-${tone}`,
    shimmer ? "badge-shimmer" : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <span className={classes}>
      <span className={pulse ? "badge-dot badge-dot-pulse" : "badge-dot"} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
