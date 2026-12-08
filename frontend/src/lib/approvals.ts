export type PendingApproval = {
  call_id: string;
  tool: string;
  arguments: Record<string, unknown>;
  reason: string;
  preview: string | null;
};

/** A stream event's payload as an approval, or null when it is not a usable one. */
export function parseApproval(payload: Record<string, unknown>): PendingApproval | null {
  if (typeof payload.call_id !== "string" || typeof payload.tool !== "string") return null;
  return {
    call_id: payload.call_id,
    tool: payload.tool,
    arguments:
      payload.arguments && typeof payload.arguments === "object"
        ? (payload.arguments as Record<string, unknown>)
        : {},
    reason: typeof payload.reason === "string" ? payload.reason : `Run ${payload.tool}`,
    preview: typeof payload.preview === "string" && payload.preview ? payload.preview : null,
  };
}

/** Add a question once, however many times the event arrives. */
export function addApproval(list: PendingApproval[], item: PendingApproval): PendingApproval[] {
  return list.some((existing) => existing.call_id === item.call_id) ? list : [...list, item];
}

export function removeApproval(list: PendingApproval[], callId: string): PendingApproval[] {
  return list.filter((item) => item.call_id !== callId);
}
