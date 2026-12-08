"use client";

import { useState } from "react";
import { DiffView } from "@/components/ToolCard";
import { ToolActivity } from "@/lib/tools";

const OUTPUT_LINE_LIMIT = 200;

function Block({ label, text }: { label: string; text: string }) {
  const lines = text.split("\n");
  const shown = lines.slice(0, OUTPUT_LINE_LIMIT).join("\n");
  return (
    <div className="mt-2">
      <p className="mb-1 text-[10px] uppercase tracking-wider text-slate-500">{label}</p>
      <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-md border border-white/10 bg-black/30 p-2 font-mono text-[11px] text-slate-200">
        {shown}
        {lines.length > OUTPUT_LINE_LIMIT && `\n… ${lines.length - OUTPUT_LINE_LIMIT} more lines`}
      </pre>
    </div>
  );
}

function Row({ item }: { item: ToolActivity }) {
  const [open, setOpen] = useState(false);
  const argsText = JSON.stringify(item.args, null, 2);
  return (
    <li className="rounded-lg border border-white/10 bg-white/[0.02]">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex w-full items-center gap-2 px-2.5 py-2 text-left"
      >
        <span className={item.success ? "text-emerald-300" : "text-red-300"} aria-hidden>
          {item.success ? "✓" : "✕"}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-mono text-xs text-slate-100">{item.name}</span>
          <span className="block truncate text-[11px] text-slate-500">
            {item.error || Object.values(item.args).find((v) => typeof v === "string")?.toString() || "no arguments"}
          </span>
        </span>
        <span className="text-[10px] text-slate-600" aria-hidden>
          {open ? "▾" : "▸"}
        </span>
      </button>
      {open && (
        <div className="border-t border-white/10 px-2.5 pb-2.5">
          {argsText !== "{}" && <Block label="Arguments" text={argsText} />}
          {item.error && <Block label="Error" text={item.error} />}
          {item.output && <Block label="Output" text={item.output} />}
          {item.diff && <DiffView diff={item.diff} />}
        </div>
      )}
    </li>
  );
}

/** Every tool call in the chat with its full arguments, output and error. */
export function ActivityList({ items }: { items: ToolActivity[] }) {
  if (!items.length) {
    return <p className="text-slate-600">No tool calls in this chat yet.</p>;
  }
  return (
    <ul className="space-y-2" aria-label="Tool calls, newest first">
      {items.map((item) => (
        <Row key={item.id} item={item} />
      ))}
    </ul>
  );
}
