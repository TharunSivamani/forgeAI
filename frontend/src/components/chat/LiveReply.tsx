"use client";

import { ThinkingBlock } from "@/components/ChatTranscript";
import { ApprovalAnswer, ApprovalCard } from "@/components/chat/ApprovalCard";
import { CopyButton, MarkdownBody } from "@/components/MarkdownBody";
import { ToolCard, summarizeArgs } from "@/components/ToolCard";
import { LiveTool } from "@/hooks/useChatStream";
import { PendingApproval } from "@/lib/approvals";

/** The reply being generated: thinking, tool calls as they run, then text. */
export function LiveReply({
  model,
  thinking,
  content,
  tools,
  approvals,
  offline,
  onAnswer,
  onStop,
}: {
  model: string;
  thinking: string;
  content: string;
  tools: LiveTool[];
  approvals: PendingApproval[];
  offline: boolean;
  onAnswer: (callId: string, answer: ApprovalAnswer) => Promise<void>;
  onStop: () => void;
}) {
  return (
    <div className="max-w-3xl rounded-2xl bg-white/5 px-4 py-3 text-sm text-slate-100">
      <div className="mb-2 flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <p className="text-[11px] uppercase tracking-wide opacity-60">assistant</p>
          {model && (
            <span className="truncate rounded border border-white/10 bg-black/20 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
              {model}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {content ? <CopyButton text={content} /> : null}
          <button type="button" className="btn-stop px-3 py-1.5 text-xs" onClick={onStop} title="Esc">
            <span className="inline-block h-2.5 w-2.5 rounded-[2px] bg-red-300" />
            Stop generating
          </button>
        </div>
      </div>
      <p role="status" className={offline ? "mb-2 text-xs text-amber-300/90" : "sr-only"}>
        {offline
          ? "Live updates unavailable. The reply will appear when it is finished."
          : "Generating a reply"}
      </p>
      {thinking ? <ThinkingBlock thinking={thinking} live /> : null}
      {tools.length > 0 && (
        <div className="mb-3 space-y-2">
          {tools.map((tool, index) => (
            <ToolCard
              key={`${tool.id}-${index}`}
              name={tool.name}
              status={tool.status}
              summary={tool.error?.slice(0, 120) || summarizeArgs(tool.args)}
              detail={
                tool.status === "running"
                  ? undefined
                  : tool.error || JSON.stringify(tool.output, null, 2)
              }
              diff={tool.diff}
            />
          ))}
        </div>
      )}
      {approvals.length > 0 && (
        <div className="mb-3 space-y-2">
          {approvals.map((approval) => (
            <ApprovalCard
              key={approval.call_id}
              approval={approval}
              onAnswer={(answer) => onAnswer(approval.call_id, answer)}
            />
          ))}
        </div>
      )}
      {content ? (
        <MarkdownBody content={content} showCopy={false} />
      ) : (
        !thinking && !tools.length && !approvals.length && <p className="text-xs text-slate-400">Starting model…</p>
      )}
    </div>
  );
}
