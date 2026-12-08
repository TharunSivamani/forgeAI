import { formatTokens } from "./format";

export type ModelInfo = {
  id: string;
  name: string;
  owner: string | null;
  /** chat | embedding | audio | image */
  kind: string;
  context_window: number | null;
  /** null: the provider does not say. */
  supports_tools: boolean | null;
  deprecation_date: string | null;
};

export type ModelCatalog = {
  profile: string | null;
  current_model: string | null;
  provider: string;
  base_url: string | null;
  models: ModelInfo[];
  count: number;
  fetched_at: string | null;
  /** True when this is an older list because the latest refresh failed. */
  stale: boolean;
  error: string | null;
  ttl_seconds: number;
};

export type ModelGroup = { label: string; models: ModelInfo[] };

const RECENT_LIMIT = 5;
const SOON_DAYS = 90;
const DAY_MS = 86_400_000;

/** "retired" once the date has passed, "soon" within 90 days, else null. */
export function deprecationStatus(
  info: Pick<ModelInfo, "deprecation_date">,
  now: Date = new Date(),
): "retired" | "soon" | null {
  if (!info.deprecation_date) return null;
  const when = Date.parse(info.deprecation_date);
  if (Number.isNaN(when)) return null;
  if (when < now.getTime()) return "retired";
  return when - now.getTime() <= SOON_DAYS * DAY_MS ? "soon" : null;
}

/** "200k", or null when the provider reports no window. */
export function contextLabel(info: Pick<ModelInfo, "context_window">): string | null {
  return info.context_window ? formatTokens(info.context_window) : null;
}

/** Every word of the query must appear in the id, name or owner. */
export function filterModels(models: ModelInfo[], query: string): ModelInfo[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return models;
  return models.filter((model) => {
    const haystack = `${model.id} ${model.name} ${model.owner ?? ""}`.toLowerCase();
    return words.every((word) => haystack.includes(word));
  });
}

function rank(model: ModelInfo): number {
  if (model.kind !== "chat") return 2;
  return model.supports_tools === false ? 1 : 0;
}

function byUsefulness(a: ModelInfo, b: ModelInfo): number {
  return rank(a) - rank(b) || a.name.localeCompare(b.name, undefined, { numeric: true });
}

/**
 * Recently used models first, then one group per owner. Within a group, chat models
 * that can use tools come first; embedding, audio and image models are listed last.
 */
export function groupModels(models: ModelInfo[], recents: string[] = []): ModelGroup[] {
  const byId = new Map(models.map((model) => [model.id, model]));
  const recent = recents
    .map((id) => byId.get(id))
    .filter((model): model is ModelInfo => Boolean(model))
    .slice(0, RECENT_LIMIT);
  const groups = new Map<string, ModelInfo[]>();
  for (const model of models) {
    const label = model.owner || "Other";
    groups.set(label, [...(groups.get(label) ?? []), model]);
  }
  const owners = [...groups.keys()].sort((a, b) => {
    if (a === "Other") return 1;
    if (b === "Other") return -1;
    return a.localeCompare(b);
  });
  return [
    ...(recent.length ? [{ label: "Recent", models: recent }] : []),
    ...owners.map((label) => ({ label, models: [...groups.get(label)!].sort(byUsefulness) })),
  ];
}

/** Put `id` first, drop duplicates, keep the newest few. */
export function pushRecent(recents: string[], id: string): string[] {
  return [id, ...recents.filter((item) => item !== id)].slice(0, RECENT_LIMIT);
}

/** The model name without a provider prefix such as "azure/". */
export function bareModelId(model: string | null | undefined): string {
  return (model ?? "").replace(/^azure\//, "");
}

/** "just now", "3 min ago", "2 h ago", "4 d ago". */
export function timeAgo(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "never";
  const seconds = Math.max(0, (now.getTime() - Date.parse(iso)) / 1000);
  if (Number.isNaN(seconds)) return "never";
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86_400) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86_400)} d ago`;
}

/** Share of the window in use, 0-100, or null when the window is unknown. */
export function contextPercent(used: number, window: number | null | undefined): number | null {
  if (!window || window <= 0) return null;
  return Math.min(100, Math.max(0, Math.round((used / window) * 100)));
}

/**
 * The model the next reply will use. A chat pinned to a model its profile does not offer
 * (the profile was switched) falls back to the profile's model, as the server does; the
 * pin itself is kept so switching back restores it.
 */
export function resolveChatModel(options: {
  pinned: string | null | undefined;
  profileModel: string;
  catalog: Pick<ModelCatalog, "profile" | "models"> | null;
  activeProfile: string | null;
}): { model: string; unavailable: string | null } {
  const pinned = bareModelId(options.pinned);
  const { catalog } = options;
  // A list fetched for another profile (a switch is still loading) proves nothing.
  const listIsCurrent =
    Boolean(catalog?.models.length) &&
    (!catalog?.profile || catalog.profile === options.activeProfile);
  if (!pinned) return { model: options.profileModel, unavailable: null };
  if (listIsCurrent && !catalog!.models.some((item) => item.id === pinned)) {
    return { model: options.profileModel, unavailable: pinned };
  }
  return { model: pinned, unavailable: null };
}
