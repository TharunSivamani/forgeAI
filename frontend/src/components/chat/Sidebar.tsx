"use client";

import Link from "next/link";
import { RefObject, useEffect, useState } from "react";
import { Session, api } from "@/lib/api";
import { formatTokens } from "@/lib/format";

export function Sidebar({
  sessions,
  activeId,
  userId,
  devIdentity,
  userName,
  tokens,
  searchRef,
  onNewChat,
  onSelect,
  onDelete,
  onClearAll,
  onExport,
  onUserId,
}: {
  sessions: Session[];
  activeId: string | null;
  userId: string;
  devIdentity: boolean;
  userName: string;
  tokens?: number;
  searchRef: RefObject<HTMLInputElement | null>;
  onNewChat: () => void;
  onSelect: (sessionId: string) => void;
  onDelete: (session: Session) => void;
  onClearAll: () => void;
  onExport?: () => void;
  onUserId: (userId: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [showSettings, setShowSettings] = useState(false);
  const needle = query.trim().toLowerCase();
  // Titles filter instantly; matches inside messages follow from the server.
  const [found, setFound] = useState<Set<string>>(new Set());
  useEffect(() => {
    setFound(new Set());
    if (needle.length < 2) return;
    let current = true;
    const timer = window.setTimeout(() => {
      api
        .searchSessions(needle, userId)
        .then((data) => current && setFound(new Set(data.session_ids)))
        .catch(() => undefined);
    }, 250);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [needle, userId]);
  const visible = needle
    ? sessions.filter(
        (item) => item.title.toLowerCase().includes(needle) || found.has(item.session_id),
      )
    : sessions;

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col overflow-hidden border-r border-white/10 bg-[#0f141b]">
      <div className="shrink-0 border-b border-white/10 p-4">
        <p className="font-display text-2xl text-orange-300">ForgeAI</p>
        <p className="mt-1 text-xs text-slate-400">Portable agent workspace</p>
        <button type="button" className="btn-forge mt-4 w-full" onClick={onNewChat}>
          New chat
        </button>
        <input
          ref={searchRef}
          className="input-forge mt-2 text-xs"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && visible[0]) onSelect(visible[0].session_id);
            if (event.key === "Escape") {
              setQuery("");
              event.currentTarget.blur();
            }
          }}
          placeholder="Search chats (Ctrl+K)"
          aria-label="Search chats"
        />
      </div>
      <div className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2">
        {visible.map((session) => (
          <div
            key={session.session_id}
            className={`group flex items-center gap-1 rounded-lg ${activeId === session.session_id ? "bg-orange-500/15 text-orange-200" : "text-slate-300 hover:bg-white/5"}`}
          >
            <button
              type="button"
              onClick={() => onSelect(session.session_id)}
              className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm"
            >
              {session.title}
            </button>
            <button
              type="button"
              title="Delete chat"
              aria-label={`Delete chat ${session.title}`}
              className="mr-1 rounded px-2 py-1 text-xs text-slate-500 opacity-0 transition focus-visible:opacity-100 group-hover:opacity-100 hover:bg-red-500/20 hover:text-red-200"
              onClick={() => onDelete(session)}
            >
              ×
            </button>
          </div>
        ))}
        {needle && !visible.length && <p className="px-3 py-2 text-xs text-slate-600">No matches</p>}
      </div>
      <div className="shrink-0 border-t border-white/10 p-3">
        <p className="mb-2 text-[10px] uppercase tracking-wider text-slate-500">Workspace</p>
        <div className="space-y-2">
          <Link href="/profiles" className="btn-ghost flex w-full">
            LLM profiles
          </Link>
          <Link href="/artifacts" className="btn-ghost flex w-full">
            Artifacts
          </Link>
          <button type="button" className="btn-ghost w-full" disabled={!onExport} onClick={onExport}>
            Export chat (JSON)
          </button>
          <button
            type="button"
            className="btn-ghost w-full text-red-200/90 hover:border-red-400/40 hover:bg-red-500/10 hover:text-red-100"
            disabled={!sessions.length}
            onClick={onClearAll}
          >
            Clear all chats
          </button>
        </div>
        <div className="mt-3 flex items-center justify-between gap-2 text-[11px] text-slate-500">
          <span className="truncate">
            {userName}
            {tokens ? ` · ${formatTokens(tokens)} tok` : ""}
          </span>
          {devIdentity && (
            <button
              type="button"
              className="text-slate-400 hover:text-slate-200"
              onClick={() => setShowSettings((value) => !value)}
              title="User settings"
              aria-label="User settings"
              aria-expanded={showSettings}
            >
              ⚙
            </button>
          )}
        </div>
        {devIdentity && showSettings && (
          <div className="mt-2 space-y-1">
            <label className="block text-[10px] uppercase tracking-wider text-slate-500">User id (development)</label>
            <input
              className="input-forge font-mono text-xs"
              value={userId}
              onChange={(event) => onUserId(event.target.value)}
            />
          </div>
        )}
      </div>
    </aside>
  );
}
