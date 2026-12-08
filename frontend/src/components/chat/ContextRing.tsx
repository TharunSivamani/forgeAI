import { formatTokens } from "@/lib/format";
import { contextPercent } from "@/lib/models";

const RADIUS = 8;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

/** Small ring showing how much of the model's context window the chat is using. */
export function ContextRing({
  used,
  window,
}: {
  /** Tokens in the latest prompt and reply. */
  used: number;
  /** The model's window, or null when the provider does not report one. */
  window: number | null;
}) {
  if (!used && !window) return null;
  const percent = contextPercent(used, window);
  const color =
    percent === null
      ? "stroke-slate-500"
      : percent >= 90
        ? "stroke-red-400"
        : percent >= 70
          ? "stroke-amber-400"
          : "stroke-emerald-400";
  const label =
    percent === null
      ? `${formatTokens(used)} tokens in context (window size unknown)`
      : `${formatTokens(used)} of ${formatTokens(window)} tokens in context (${percent}%)`;
  return (
    <span
      className="inline-flex items-center gap-1.5 text-[11px] text-slate-400"
      title={label}
      role="img"
      aria-label={label}
    >
      <svg width="20" height="20" viewBox="0 0 20 20" className="-rotate-90">
        <circle cx="10" cy="10" r={RADIUS} fill="none" strokeWidth="2.5" className="stroke-white/10" />
        {percent !== null && (
          <circle
            cx="10"
            cy="10"
            r={RADIUS}
            fill="none"
            strokeWidth="2.5"
            strokeLinecap="round"
            className={color}
            strokeDasharray={CIRCUMFERENCE}
            strokeDashoffset={CIRCUMFERENCE * (1 - percent / 100)}
          />
        )}
      </svg>
      <span className="hidden tabular-nums sm:inline">
        {percent === null ? formatTokens(used) : `${percent}%`}
      </span>
    </span>
  );
}
