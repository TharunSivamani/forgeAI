"use client";

import { useRef, useState } from "react";
import { api } from "@/lib/api";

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
  const abortRef = useRef<AbortController | null>(null);
  const sourceRef = useRef<EventSource | null>(null);

  function reset() {
    setThinking("");
    setContent("");
    setTools([]);
  }

  function handleEvent(sessionId: string, type: string, payload: Record<string, unknown>) {
    const text = (key: string) => (typeof payload[key] === "string" ? (payload[key] as string) : "");
    if (type === "ThinkingDelta") setThinking((prev) => prev + text("delta"));
    if (type === "ContentDelta") setContent((prev) => prev + text("delta"));
    if (type === "AssistantThinking") setThinking(text("thinking"));
    if (type === "AssistantMessage") setContent(text("content"));
    if (type === "SessionTitle") handlers.onTitle(sessionId, text("title"));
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

    const source = new EventSource(api.streamUrl(sessionId));
    sourceRef.current = source;
    const ready = new Promise<void>((resolve) => {
      source.onmessage = (message) => {
        const data = JSON.parse(message.data) as {
          type: string;
          payload?: Record<string, unknown>;
        };
        if (data.type === "subscribed") resolve();
        else if (data.type === "ChatCompleted") source.close();
        else handleEvent(sessionId, data.type, data.payload || {});
      };
      // Without a stream the reply still arrives with the chat request.
      source.onerror = () => {
        source.close();
        resolve();
      };
    });

    try {
      await ready;
      if (controller.signal.aborted) return null;
      return await send(controller.signal);
    } catch (err) {
      if (controller.signal.aborted) return null;
      throw err;
    } finally {
      source.close();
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

  return { runningId, thinking, content, tools, run, stop };
}
