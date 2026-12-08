import type { Message } from "@/lib/api";

export type ToolPayload = {
  success?: boolean;
  output?: unknown;
  error?: string | null;
  metadata?: Record<string, unknown>;
};

export type ToolActivity = {
  id: string;
  name: string;
  args: Record<string, unknown>;
  success: boolean;
  output: string;
  error: string | null;
  diff: string | null;
  createdAt: string;
};

export function parseToolPayload(content: string): ToolPayload | null {
  try {
    const parsed = JSON.parse(content);
    if (parsed && typeof parsed === "object") return parsed as ToolPayload;
  } catch {
    // not JSON
  }
  return null;
}

/** Arguments of every tool call, keyed by call id. */
export function toolArguments(messages: Message[]): Map<string, Record<string, unknown>> {
  const found = new Map<string, Record<string, unknown>>();
  for (const message of messages) {
    const calls = message.metadata?.tool_calls;
    if (!Array.isArray(calls)) continue;
    for (const call of calls as Array<{ id: string; function?: { arguments?: string } }>) {
      try {
        found.set(call.id, JSON.parse(call.function?.arguments || "{}"));
      } catch {
        // show the call without arguments
      }
    }
  }
  return found;
}

function asText(value: unknown): string {
  if (value == null) return "";
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

/** Every tool call in a chat, newest first, with its full arguments and output. */
export function extractToolActivity(messages: Message[]): ToolActivity[] {
  const args = toolArguments(messages);
  const found: ToolActivity[] = [];
  for (const message of messages) {
    if (message.role !== "tool") continue;
    const payload = parseToolPayload(message.content);
    const callId = String(message.metadata?.tool_call_id ?? message.message_id);
    const success =
      typeof message.metadata?.success === "boolean"
        ? message.metadata.success
        : Boolean(payload?.success);
    found.push({
      id: message.message_id,
      name: typeof message.metadata?.tool === "string" ? message.metadata.tool : "tool",
      args: args.get(callId) ?? {},
      success,
      output: asText(payload ? payload.output : message.content),
      error: payload?.error ? String(payload.error) : null,
      diff: typeof payload?.metadata?.diff === "string" ? payload.metadata.diff : null,
      createdAt: message.created_at,
    });
  }
  return found.reverse();
}
