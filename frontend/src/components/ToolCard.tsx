"use client";

import { useState } from "react";

const ARG_KEYS = ["command", "path", "pattern", "code", "expression", "query", "url", "action"];

/** One-line preview of a tool call's most relevant argument. */
export function summarizeArgs(args: Record<string, unknown>): string {
  for (const key of ARG_KEYS) {
    if (typeof args[key] === "string") return (args[key] as string).replace(/\s+/g, " ");
  }
  return Object.keys(args).length ? JSON.stringify(args) : "";
}

const DIFF_PREVIEW_LINES = 20;

export function DiffView({ diff }: { diff: string }) {
  const [expanded, setExpanded] = useState(false);
  const lines = diff.split("\n");
  const hidden = expanded ? 0 : Math.max(0, lines.length - DIFF_PREVIEW_LINES);
  return (
    <pre className="mt-2 max-h-64 overflow-auto rounded-lg border border-white/10 bg-black/30 p-2 font-mono text-[11px] leading-relaxed">
      {lines.slice(0, lines.length - hidden).map((line, index) => {
        const header = line.startsWith("+++") || line.startsWith("---");
        const color = header
          ? "text-slate-500"
          : line.startsWith("+")
            ? "text-emerald-300"
            : line.startsWith("-")
              ? "text-red-300"
              : line.startsWith("@@")
                ? "text-cyan-300/70"
                : "text-slate-400";
        return (
          <div key={index} className={`whitespace-pre ${color}`}>
            {line || " "}
          </div>
        );
      })}
      {hidden > 0 && (
        <button type="button" className="mt-1 text-slate-400 underline" onClick={() => setExpanded(true)}>
          Show {hidden} more lines
        </button>
      )}
    </pre>
  );
}

const STYLES = {
  running: "border-cyan-500/25 bg-cyan-500/10 text-cyan-100",
  ok: "border-emerald-500/25 bg-emerald-500/10 text-emerald-100",
  failed: "border-red-400/30 bg-red-500/10 text-red-100",
};
const MARKS = { running: "…", ok: "✓", failed: "✕" };

export function ToolCard({
  name,
  status,
  summary,
  detail,
  diff,
}: {
  name: string;
  status: "running" | "ok" | "failed";
  summary: string;
  detail?: string;
  diff?: string | null;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className={`rounded-xl border px-3 py-2 ${STYLES[status]}`}>
      <button
        type="button"
        className="flex w-full items-start justify-between gap-3 text-left"
        onClick={() => setOpen((value) => !value)}
        disabled={!detail}
        aria-expanded={detail ? open : undefined}
      >
        <div className="min-w-0">
          <p className="font-mono text-[12px] font-medium">
            <span className={status === "running" ? "animate-pulse" : ""}>{MARKS[status]}</span>{" "}
            {name}
          </p>
          <p className="mt-0.5 truncate font-mono text-[11px] opacity-80">{summary}</p>
        </div>
        {detail ? (
          <span className="shrink-0 text-[10px] uppercase tracking-wider opacity-50">
            {open ? "Hide" : "Details"}
          </span>
        ) : null}
      </button>
      {diff ? <DiffView diff={diff} /> : null}
      {open && detail && (
        <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap border-t border-white/10 pt-2 font-mono text-[11px] leading-relaxed opacity-90">
          {detail}
        </pre>
      )}
    </div>
  );
}
