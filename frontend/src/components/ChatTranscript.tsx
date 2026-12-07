"use client";

import { useEffect, useMemo, useState } from "react";
import { Message, api } from "@/lib/api";
import { CopyButton, MarkdownBody } from "@/components/MarkdownBody";
import { ToolCard, summarizeArgs } from "@/components/ToolCard";
import { formatTokens } from "@/lib/format";

function pretty(content: string) {
  try {
    const parsed = JSON.parse(content);
    return JSON.stringify(parsed, null, 2);
  } catch {
    return content;
  }
}

function parseToolPayload(content: string): {
  success?: boolean;
  output?: unknown;
  error?: string | null;
  metadata?: Record<string, unknown>;
} | null {
  try {
    const parsed = JSON.parse(content);
    if (parsed && typeof parsed === "object") return parsed as {
      success?: boolean;
      output?: unknown;
      error?: string | null;
      metadata?: Record<string, unknown>;
    };
  } catch {
    // ignore
  }
  return null;
}

function describeTool(message: Message, args: Record<string, unknown>) {
  const payload = parseToolPayload(message.content);
  const name = typeof message.metadata?.tool === "string" ? message.metadata.tool : "tool";
  const success =
    typeof message.metadata?.success === "boolean"
      ? message.metadata.success
      : Boolean(payload?.success);
  const output = payload?.output != null ? String(payload.output) : "";
  const diff = typeof payload?.metadata?.diff === "string" ? payload.metadata.diff : null;
  const summary =
    (!success && payload?.error?.slice(0, 120)) ||
    summarizeArgs(args) ||
    output.slice(0, 80) ||
    (success ? "ok" : "failed");
  return { name, success, summary, diff, detail: pretty(message.content) };
}

/** Arguments of every tool call, keyed by call id. */
function toolArguments(messages: Message[]): Map<string, Record<string, unknown>> {
  const found = new Map<string, Record<string, unknown>>();
  for (const message of messages) {
    const calls = message.metadata?.tool_calls;
    if (!Array.isArray(calls)) continue;
    for (const call of calls as Array<{ id: string; function?: { arguments?: string } }>) {
      try {
        found.set(call.id, JSON.parse(call.function?.arguments || "{}"));
      } catch {
        // show the card without arguments
      }
    }
  }
  return found;
}

function ThinkingBlock({
  thinking,
  defaultOpen = false,
  live = false,
}: {
  thinking: string;
  defaultOpen?: boolean;
  live?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen || live);
  useEffect(() => {
    if (live) setOpen(true);
  }, [live]);
  return (
    <div className="mb-3 overflow-hidden rounded-xl border border-violet-400/20 bg-violet-500/5">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-xs text-violet-200/90"
      >
        <span className="inline-flex items-center gap-2 font-medium tracking-wide">
          <span
            className={`h-1.5 w-1.5 rounded-full ${live ? "animate-pulse bg-violet-300" : "bg-violet-400/70"}`}
          />
          {live ? "Thinking…" : "Thought"}
        </span>
        <span className="text-[11px] uppercase tracking-wider text-violet-300/60">
          {open ? "Hide" : "Show"}
        </span>
      </button>
      {open && (
        <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap border-t border-violet-400/10 px-3 py-2 font-mono text-[12px] leading-relaxed text-violet-100/75">
          {thinking}
        </pre>
      )}
    </div>
  );
}

function AttachmentThumbs({
  sessionId,
  attachments,
}: {
  sessionId: string | null;
  attachments?: Array<{ name: string; kind?: string; previewUrl?: string; missing?: boolean }>;
}) {
  if (!attachments?.length) return null;
  return (
    <div className="mb-2 flex flex-wrap gap-2">
      {attachments.map((item) => {
        if (item.missing) {
          return (
            <span
              key={item.name}
              className="rounded-lg border border-dashed border-white/20 px-2 py-1 font-mono text-[11px] text-slate-500"
            >
              {item.name} (deleted)
            </span>
          );
        }
        const src =
          item.previewUrl ||
          (sessionId && item.kind === "image"
            ? api.fileUrl(sessionId, "upload", item.name)
            : null);
        if (src) {
          return (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              key={item.name}
              src={src}
              alt={item.name}
              className="h-24 w-24 rounded-lg border border-white/10 object-cover"
            />
          );
        }
        return (
          <span
            key={item.name}
            className="rounded-lg border border-white/10 bg-black/20 px-2 py-1 font-mono text-[11px]"
          >
            {item.name}
          </span>
        );
      })}
    </div>
  );
}

type TranscriptItem =
  | { kind: "user" | "assistant"; message: Message }
  | { kind: "tools"; id: string; messages: Message[]; thinking?: string | null };

function buildTranscript(messages: Message[]): TranscriptItem[] {
  const items: TranscriptItem[] = [];
  let index = 0;
  while (index < messages.length) {
    const message = messages[index];
    if (message.role === "user") {
      items.push({ kind: "user", message });
      index += 1;
      continue;
    }

    if (message.role === "tool") {
      const tools: Message[] = [];
      while (index < messages.length && messages[index].role === "tool") {
        tools.push(messages[index]);
        index += 1;
      }
      items.push({ kind: "tools", id: tools[0]?.message_id || `tools-${index}`, messages: tools });
      continue;
    }

    if (message.role === "assistant") {
      const hasToolCalls = Array.isArray(message.metadata?.tool_calls)
        ? message.metadata.tool_calls.length > 0
        : false;
      const thinking =
        typeof message.metadata?.thinking === "string" ? message.metadata.thinking : null;
      const text = (message.content || "").trim();

      // Tool-call-only assistant turns: fold into the following tool results.
      if (hasToolCalls || (!text && index + 1 < messages.length && messages[index + 1].role === "tool")) {
        const tools: Message[] = [];
        let cursor = index + 1;
        while (cursor < messages.length && messages[cursor].role === "tool") {
          tools.push(messages[cursor]);
          cursor += 1;
        }
        if (tools.length) {
          items.push({
            kind: "tools",
            id: message.message_id,
            messages: tools,
            thinking: text ? null : thinking,
          });
          index = cursor;
          continue;
        }
      }

      items.push({ kind: "assistant", message });
      index += 1;
      continue;
    }

    // Unknown roles — show as assistant-like
    items.push({ kind: "assistant", message });
    index += 1;
  }
  return items;
}

function formatUsage(usage: unknown): string {
  if (!usage || typeof usage !== "object") return "";
  const data = usage as { prompt_tokens?: number; completion_tokens?: number; cost_usd?: number };
  const total = (data.prompt_tokens || 0) + (data.completion_tokens || 0);
  if (!total) return "";
  const cost = typeof data.cost_usd === "number" ? ` · $${data.cost_usd.toFixed(4)}` : "";
  return `${formatTokens(total)} tok${cost}`;
}

export function ChatTranscript({
  messages,
  sessionId,
  onRetry,
}: {
  messages: Message[];
  sessionId: string | null;
  onRetry?: () => void;
}) {
  const items = useMemo(() => buildTranscript(messages), [messages]);
  const args = useMemo(() => toolArguments(messages), [messages]);

  return (
    <>
      {items.map((item, index) => {
        if (item.kind === "tools") {
          const cards = item.messages.map((message) => ({
            id: message.message_id,
            ...describeTool(message, args.get(String(message.metadata?.tool_call_id)) || {}),
          }));
          const failed = cards.some((card) => !card.success);
          return (
            <div
              key={item.id}
              className={`max-w-3xl space-y-2 rounded-2xl border px-4 py-3 ${failed
                ? "border-red-400/20 bg-red-500/5"
                : "border-cyan-500/20 bg-cyan-500/5"
                }`}
            >
              <p className="text-[11px] uppercase tracking-wide text-slate-400">
                {cards.length === 1 ? "Tool" : `${cards.length} tools`}
              </p>
              {item.thinking ? <ThinkingBlock thinking={item.thinking} /> : null}
              <div className="space-y-2">
                {cards.map((card) => (
                  <ToolCard
                    key={card.id}
                    name={card.name}
                    status={card.success ? "ok" : "failed"}
                    summary={card.summary}
                    detail={card.detail}
                    diff={card.diff}
                  />
                ))}
              </div>
            </div>
          );
        }

        if (item.message.metadata?.compaction) {
          return (
            <details key={item.message.message_id} className="max-w-3xl text-xs text-slate-500">
              <summary className="cursor-pointer">Earlier history was summarized</summary>
              <MarkdownBody content={item.message.content} showCopy={false} />
            </details>
          );
        }

        const message = item.message;
        const thinking =
          typeof message.metadata?.thinking === "string" ? message.metadata.thinking : null;
        const attachments = Array.isArray(message.metadata?.attachments)
          ? message.metadata.attachments
          : undefined;
        const text = (message.content || "").trim();
        if (item.kind === "assistant" && !text && !thinking) {
          return null;
        }

        return (
          <div
            key={message.message_id}
            className={`max-w-3xl rounded-2xl px-4 py-3 text-sm ${item.kind === "user"
                ? "ml-auto bg-orange-500/20 text-orange-50"
                : message.metadata?.stopped === "llm_error"
                  ? "border border-red-400/30 bg-red-500/10 text-red-100"
                  : "bg-white/5 text-slate-100"
              }`}
          >
            <div className="mb-1 flex items-center justify-between gap-3">
              <div className="flex min-w-0 items-center gap-2">
                <p className="text-[11px] uppercase tracking-wide opacity-60">{message.role}</p>
                {item.kind === "assistant" &&
                  typeof message.metadata?.model === "string" &&
                  message.metadata.model && (
                    <span
                      className="truncate rounded border border-white/10 bg-black/20 px-1.5 py-0.5 font-mono text-[10px] text-slate-400"
                      title={
                        [
                          message.metadata.profile,
                          message.metadata.provider,
                          message.metadata.model,
                        ]
                          .filter(Boolean)
                          .join(" · ")
                      }
                    >
                      {message.metadata.model}
                    </span>
                  )}
              </div>
              <div className="flex shrink-0 items-center gap-2">
                {item.kind === "assistant" && (
                  <span className="text-[10px] text-slate-500">
                    {formatUsage(message.metadata?.usage)}
                  </span>
                )}
                {onRetry && item.kind === "assistant" && index === items.length - 1 && (
                  <button
                    type="button"
                    className="rounded-md border border-white/10 bg-black/20 px-2 py-1 text-[11px] text-slate-300 hover:border-white/25 hover:text-slate-100"
                    onClick={onRetry}
                    title="Redo the last turn (file changes are kept)"
                  >
                    Retry
                  </button>
                )}
                {text && text !== "(attachment)" && <CopyButton text={text} />}
              </div>
            </div>
            {item.kind === "user" && (
              <AttachmentThumbs sessionId={sessionId} attachments={attachments} />
            )}
            {item.kind === "assistant" && thinking && <ThinkingBlock thinking={thinking} />}
            {text && text !== "(attachment)" && (
              item.kind === "user" ? (
                <pre className="whitespace-pre-wrap font-mono text-[13px] leading-relaxed">
                  {text}
                </pre>
              ) : (
                <MarkdownBody content={text} showCopy={false} />
              )
            )}
          </div>
        );
      })}
    </>
  );
}

export { ThinkingBlock, AttachmentThumbs };
