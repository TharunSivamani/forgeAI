import type { PendingApproval } from "@/lib/approvals";
import type { ModelCatalog } from "@/lib/models";

const API_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ||
  "http://127.0.0.1:8000";

// Must match the server's API_KEY. It is bundled into the UI, so anyone who can
// load the UI can read it.
const API_KEY = process.env.NEXT_PUBLIC_API_KEY || "";
const authHeaders: Record<string, string> = API_KEY ? { "X-API-Key": API_KEY } : {};

// EventSource, <img> and <a> cannot send headers, so the API sets a cookie for them.
// The UI and API must be opened on the same host name for the browser to send it.
let browserSession: Promise<unknown> | null = null;

function ensureBrowserSession(): Promise<unknown> {
  if (!API_KEY) return Promise.resolve();
  browserSession ??= fetch(`${API_URL}/auth/session`, {
    method: "POST",
    headers: authHeaders,
    credentials: "include",
  }).catch(() => {
    browserSession = null; // try again on the next request
  });
  return browserSession;
}

/** FastAPI errors arrive as {"detail": "..."}; show just the message. */
async function toError(response: Response): Promise<Error> {
  const text = await response.text();
  try {
    const detail = (JSON.parse(text) as { detail?: unknown }).detail;
    if (typeof detail === "string") return new Error(detail);
  } catch {
    // not JSON
  }
  return new Error(text || `HTTP ${response.status}`);
}

async function request<T>(
  path: string,
  init?: RequestInit,
  userId?: string,
): Promise<T> {
  await ensureBrowserSession();
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders,
      ...(userId ? { "X-Forge-User": userId } : {}),
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!response.ok) {
    throw await toError(response);
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export type MessageAttachment = {
  name: string;
  kind?: string;
  mime?: string;
  bytes?: number;
  path?: string;
  previewUrl?: string;
  missing?: boolean;
  deleted_at?: string;
};

export type Message = {
  message_id: string;
  role: string;
  content: string;
  metadata?: {
    thinking?: string;
    attachments?: MessageAttachment[];
    model?: string;
    provider?: string;
    profile?: string;
    [key: string]: unknown;
  };
  created_at: string;
};

export type Session = {
  session_id: string;
  user_id: string;
  title: string;
  model?: string;
  /** Set when this chat was pinned to a model; null/absent follows the profile. */
  model_override?: string | null;
  project_root?: string | null;
  updated_at?: string;
  created_at?: string;
};

export type ProjectTreeEntry = {
  name: string;
  path: string;
  type: "file" | "dir" | string;
  size?: number;
};

export type UserArtifact = {
  session_id: string;
  session_title: string;
  kind: "upload" | "artifact" | "workspace" | string;
  name: string;
  size: number;
  modified_at: string;
  url: string;
  retained?: boolean;
};

export const api = {
  me: (userId?: string) =>
    request<{
      user_id: string;
      name: string;
      role: string;
      stats: Record<string, number>;
      dev_identity?: boolean;
    }>(
      "/users/me",
      undefined,
      userId,
    ),
  sessions: (userId?: string) =>
    request<{ sessions: Session[] }>("/sessions", undefined, userId),
  createSession: (title = "New chat", userId?: string, projectRoot?: string) =>
    request<Session>(
      "/sessions",
      {
        method: "POST",
        body: JSON.stringify({
          title,
          ...(projectRoot ? { project_root: projectRoot } : {}),
        }),
      },
      userId,
    ),
  deleteSession: (sessionId: string, userId?: string, keepArtifacts = true) =>
    request<{ deleted: boolean; session_id: string; keep_artifacts?: boolean }>(
      `/sessions/${sessionId}?keep_artifacts=${keepArtifacts ? "true" : "false"}`,
      { method: "DELETE" },
      userId,
    ),
  deleteAllSessions: (userId?: string, keepArtifacts = true) =>
    request<{
      deleted: number;
      keep_artifacts: boolean;
      artifacts_retained: number;
    }>(
      `/sessions?keep_artifacts=${keepArtifacts ? "true" : "false"}`,
      { method: "DELETE" },
      userId,
    ),
  updateSession: (
    sessionId: string,
    body: { title?: string; model?: string | null },
    userId?: string,
  ) =>
    request<{ session_id: string; title: string; model_override: string | null }>(
      `/sessions/${sessionId}`,
      { method: "PATCH", body: JSON.stringify(body) },
      userId,
    ),
  decideApproval: (
    sessionId: string,
    callId: string,
    body: { allow: boolean; scope?: "once" | "chat"; feedback?: string },
    userId?: string,
  ) =>
    request<{ resolved: boolean; call_id: string }>(
      `/sessions/${sessionId}/approvals/${encodeURIComponent(callId)}`,
      { method: "POST", body: JSON.stringify(body) },
      userId,
    ),
  pendingApprovals: (sessionId: string, userId?: string) =>
    request<{ approvals: PendingApproval[] }>(
      `/sessions/${sessionId}/approvals`,
      undefined,
      userId,
    ),
  systemDefaults: () => request<{ project_root: string | null }>("/system/defaults"),
  setProject: (sessionId: string, path: string, userId?: string) =>
    request<Session>(
      `/sessions/${sessionId}/project`,
      { method: "PUT", body: JSON.stringify({ path }) },
      userId,
    ),
  projectTree: (sessionId: string, path = ".", depth = 2, userId?: string) =>
    request<{
      session_id: string;
      project_root: string;
      path: string;
      entries: ProjectTreeEntry[];
      /** True when the folder had more entries than one listing returns. */
      truncated?: boolean;
    }>(
      `/sessions/${sessionId}/project/tree?path=${encodeURIComponent(path)}&depth=${depth}`,
      undefined,
      userId,
    ),
  projectFile: (sessionId: string, path: string, userId?: string) =>
    request<{ path: string; content: string; size: number }>(
      `/sessions/${sessionId}/project/file?path=${encodeURIComponent(path)}`,
      undefined,
      userId,
    ),
  sandboxStatus: (userId?: string) =>
    request<{
      configured: string;
      effective: string;
      docker_available: boolean;
    }>("/sandbox/status", undefined, userId),
  browseFolder: (userId?: string) =>
    request<{ cancelled: boolean; path: string | null }>(
      "/system/browse-folder",
      { method: "POST" },
      userId,
    ),
  messages: (sessionId: string, userId?: string) =>
    request<{ messages: Message[] }>(
      `/sessions/${sessionId}/messages`,
      undefined,
      userId,
    ),
  chat: (
    sessionId: string,
    content: string,
    userId?: string,
    attachments: string[] = [],
    signal?: AbortSignal,
  ) =>
    request<{
      content: string;
      steps: number;
      cancelled?: boolean;
      stats: Record<string, number>;
      messages: Message[];
    }>(
      `/sessions/${sessionId}/chat`,
      {
        method: "POST",
        body: JSON.stringify({ content, attachments }),
        signal,
      },
      userId,
    ),
  deleteLastTurn: (sessionId: string, userId?: string) =>
    request<{ content: string; attachments: string[] }>(
      `/sessions/${sessionId}/messages/last-turn`,
      { method: "DELETE" },
      userId,
    ),
  cancelChat: (sessionId: string, userId?: string) =>
    request<{ cancelled: boolean; session_id: string }>(
      `/sessions/${sessionId}/chat/cancel`,
      { method: "POST" },
      userId,
    ),
  stats: (userId?: string) =>
    request<Record<string, number>>("/stats/me", undefined, userId),
  sessionStats: (sessionId: string, userId?: string) =>
    request<Record<string, number>>(
      `/sessions/${sessionId}/stats`,
      undefined,
      userId,
    ),
  files: (sessionId: string, userId?: string) =>
    request<{
      uploads: Array<{ name: string; size: number }>;
      artifacts: Array<{ name: string; size: number }>;
      workspace: Array<{ name: string; size: number }>;
    }>(`/sessions/${sessionId}/files`, undefined, userId),
  artifacts: (userId?: string) =>
    request<{ artifacts: UserArtifact[] }>("/artifacts", undefined, userId),
  deleteFile: (
    sessionId: string,
    kind: "upload" | "artifact" | "workspace",
    filename: string,
    userId?: string,
    retained = false,
  ) =>
    retained
      ? request<{
          session_id: string;
          kind: string;
          name: string;
          retained?: boolean;
        }>(
          `/retained-artifacts/${sessionId}/${encodeURIComponent(filename)}`,
          { method: "DELETE" },
          userId,
        )
      : request<{
          session_id: string;
          kind: string;
          name: string;
          messages_updated: number;
        }>(
          `/sessions/${sessionId}/files/${kind}/${encodeURIComponent(filename)}`,
          { method: "DELETE" },
          userId,
        ),
  upload: async (
    sessionId: string,
    file: File,
    userId?: string,
    options?: { attach?: boolean },
  ) => {
    const body = new FormData();
    body.append("file", file);
    const query = options?.attach ? "?attach=true" : "";
    const response = await fetch(`${API_URL}/sessions/${sessionId}/upload${query}`, {
      method: "POST",
      headers: { ...authHeaders, ...(userId ? { "X-Forge-User": userId } : {}) },
      body,
    });
    if (!response.ok) throw await toError(response);
    return response.json() as Promise<{
      filename: string;
      bytes: number;
      attach?: boolean;
    }>;
  },
  fileUrl: (sessionId: string, kind: "upload" | "artifact" | "workspace", filename: string) =>
    `${API_URL}/sessions/${sessionId}/files/${kind}/${encodeURIComponent(filename)}`,
  streamUrl: (sessionId: string) => `${API_URL}/sessions/${sessionId}/stream`,
  openStream: (sessionId: string) =>
    new EventSource(`${API_URL}/sessions/${sessionId}/stream`, {
      withCredentials: Boolean(API_KEY),
    }),
  searchSessions: (query: string, userId?: string) =>
    request<{ session_ids: string[] }>(
      `/sessions/search?q=${encodeURIComponent(query)}`,
      undefined,
      userId,
    ),
  tools: () =>
    request<{ tools: Array<{ name: string; description: string; permissions?: string[] }> }>(
      "/tools",
    ),
  metrics: () => request<Record<string, unknown>>("/metrics"),
  llmProviders: () =>
    request<{ providers: string[]; defaults: Record<string, string | null> }>("/llm/providers"),
  llmProfiles: () =>
    request<{
      active: string | null;
      resolved: {
        profile: string | null;
        provider: string;
        model: string;
        base_url: string | null;
      };
      profiles: LLMProfile[];
    }>("/llm/profiles"),
  saveLlmProfile: (body: {
    name: string;
    provider: string;
    base_url?: string | null;
    api_key?: string | null;
    model?: string | null;
    activate?: boolean;
  }) =>
    request<LLMProfile>("/llm/profiles", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  activateLlmProfile: (name: string) =>
    request<{
      active: string;
      resolved: {
        profile: string | null;
        provider: string;
        model: string;
        base_url: string | null;
      };
    }>(`/llm/profiles/${encodeURIComponent(name)}/activate`, { method: "POST" }),
  deleteLlmProfile: (name: string) =>
    request<{ deleted: boolean; name: string; active: string | null }>(
      `/llm/profiles/${encodeURIComponent(name)}`,
      { method: "DELETE" },
    ),
  /** Cached, annotated model list; `refresh` re-fetches from the provider now. */
  models: (options?: { profile?: string | null; refresh?: boolean }) => {
    const query = new URLSearchParams();
    if (options?.profile) query.set("profile", options.profile);
    if (options?.refresh) query.set("refresh", "true");
    const suffix = query.toString() ? `?${query}` : "";
    return request<ModelCatalog>(`/llm/models${suffix}`);
  },
  llmModels: (body: {
    provider: string;
    base_url?: string | null;
    api_key?: string | null;
    profile?: string | null;
  }) =>
    request<{
      provider: string;
      base_url: string | null;
      models: string[];
      count?: number;
      error?: string | null;
    }>("/llm/models", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};

export type LLMProfile = {
  name: string;
  provider: string;
  base_url?: string | null;
  model?: string | null;
  api_key?: string | null;
  has_api_key?: boolean;
  created_at?: string;
  updated_at?: string;
};

export type ToolManifest = {
  name: string;
  description: string;
  permissions?: string[];
};

export { API_URL };
