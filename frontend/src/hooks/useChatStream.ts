"use client";

import { useRef, useState } from "react";
import { api } from "@/lib/api";
import { PendingApproval, addApproval, parseApproval, removeApproval } from "@/lib/approvals";

export type LiveTool = {
  id: string;
  name: string;
  args: Record<string, unknown>;
  status: "running" | "ok" | "failed";
  output?: unknown;
  error?: string | null;
  diff?: string | null;
};

type Handlers = {
  onTitle: (sessionId: string, title: string) => void;
  onFilesChanged: (sessionId: string) => void;
};

const FILE_CHANGING_TOOLS = ["write_file", "patch", "filesystem", "terminal", "python"];

/** Runs one chat request while collecting the session's event stream. */
export function useChatStream(userId: string, handlers: Handlers) {
  const [runningId, setRunningId] = useState<string | null>(null);
  const [thinking, setThinking] = useState("");
  const [content, setContent] = useState("");
  const [tools, setTools] = useState<LiveTool[]>([]);
  const [offline, setOffline] = useState(false);
  // Tool calls waiting for the user to allow or deny them.
  const [approvals, setApprovals] = useState<PendingApproval[]>([]);
  const abortRef = useRef<AbortController | null>(null);
  const sourceRef = useRef<EventSource | null>(null);

  function reset() {
    setThinking("");
    setContent("");
    setTools([]);
    setApprovals([]);
    setOffline(false);
  }

  /** Open the event stream, retrying once. The reply arrives either way. */
  function subscribe(sessionId: string, signal: AbortSignal, retries = 1): Promise<void> {
    const source = api.openStream(sessionId);
    sourceRef.current = source;
    return new Promise<void>((resolve) => {
      source.onmessage = (message) => {
        let data: { type: string; payload?: Record<string, unknown> };
        try {
          data = JSON.parse(message.data);
        } catch {
          console.warn("Ignored a malformed stream message");
          return;
        }
        if (data.type === "subscribed") resolve();
        else if (data.type === "ChatCompleted") source.close();
        else handleEvent(sessionId, data.type, data.payload || {});
      };
      source.onerror = () => {
        source.close();
        if (retries > 0 && !signal.aborted) {
          void subscribe(sessionId, signal, retries - 1).then(resolve);
          return;
        }
        if (!signal.aborted) setOffline(true);
        resolve();
      };
    });
  }

  function handleEvent(sessionId: string, type: string, payload: Record<string, unknown>) {
    const text = (key: string) => (typeof payload[key] === "string" ? (payload[key] as string) : "");
    if (type === "ThinkingDelta") setThinking((prev) => prev + text("delta"));
    if (type === "ContentDelta") setContent((prev) => prev + text("delta"));
    if (type === "AssistantThinking") setThinking(text("thinking"));
    if (type === "AssistantMessage") setContent(text("content"));
    if (type === "SessionTitle") handlers.onTitle(sessionId, text("title"));
    if (type === "ToolApprovalRequested") {
      const approval = parseApproval(payload);
      if (approval) setApprovals((prev) => addApproval(prev, approval));
    }
    if (type === "ToolApprovalResolved") {
      setApprovals((prev) => removeApproval(prev, text("call_id")));
    }
    if (type === "ToolStarted") {
      setTools((prev) => [
        ...prev,
        {
          id: text("call_id"),
          name: text("tool"),
          args: (payload.arguments as Record<string, unknown>) || {},
          status: "running",
        },
      ]);
    }
    if (type === "ToolFinished") {
      setTools((prev) =>
        prev.map((tool) =>
          tool.id === text("call_id") && tool.status === "running"
            ? {
                ...tool,
                status: payload.success ? "ok" : "failed",
                output: payload.output,
                error: text("error") || null,
                diff: text("diff") || null,
              }
            : tool,
        ),
      );
      if (FILE_CHANGING_TOOLS.includes(text("tool"))) handlers.onFilesChanged(sessionId);
    }
  }

  /**
   * Subscribe, then call send(). Resolves with its result, or null if the user
   * stopped the turn. Other errors are thrown.
   */
  async function run<T>(
    sessionId: string,
    send: (signal: AbortSignal) => Promise<T>,
  ): Promise<T | null> {
    const controller = new AbortController();
    abortRef.current = controller;
    sourceRef.current?.close();
    reset();
    setRunningId(sessionId);

    const ready = subscribe(sessionId, controller.signal);

    try {
      await ready;
      if (controller.signal.aborted) return null;
      return await send(controller.signal);
    } catch (err) {
      if (controller.signal.aborted) return null;
      throw err;
    } finally {
      sourceRef.current?.close();
      if (abortRef.current === controller) {
        abortRef.current = null;
        setRunningId(null);
        reset();
      }
    }
  }

  async function stop() {
    if (!runningId) return;
    try {
      await api.cancelChat(runningId, userId);
    } catch {
      // best-effort; the UI unlocks either way
    }
    abortRef.current?.abort();
    sourceRef.current?.close();
  }

  function answered(callId: string) {
    setApprovals((prev) => removeApproval(prev, callId));
  }

  return { runningId, thinking, content, tools, offline, approvals, answered, run, stop };
}
