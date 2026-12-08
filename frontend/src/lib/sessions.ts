import type { Session } from "@/lib/api";

export type SessionGroup = { label: string; sessions: Session[] };

const DAY_MS = 86_400_000;

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

/** Last folder name of a path, handling both separators; null for no path. */
export function folderName(path: string | null | undefined): string | null {
  if (!path) return null;
  const parts = path.split(/[/\\]/).filter(Boolean);
  return parts[parts.length - 1] ?? path;
}

/** Today / Yesterday / Previous 7 days / Older, keeping the given order inside each. */
export function groupSessionsByDate(sessions: Session[], now: Date = new Date()): SessionGroup[] {
  const today = startOfDay(now);
  const buckets: SessionGroup[] = [
    { label: "Today", sessions: [] },
    { label: "Yesterday", sessions: [] },
    { label: "Previous 7 days", sessions: [] },
    { label: "Older", sessions: [] },
  ];
  for (const session of sessions) {
    const stamp = Date.parse(session.updated_at || session.created_at || "");
    const day = Number.isNaN(stamp) ? 0 : startOfDay(new Date(stamp));
    const age = Math.round((today - day) / DAY_MS);
    const index = age <= 0 ? 0 : age === 1 ? 1 : age <= 7 ? 2 : 3;
    buckets[index].sessions.push(session);
  }
  return buckets.filter((bucket) => bucket.sessions.length);
}
