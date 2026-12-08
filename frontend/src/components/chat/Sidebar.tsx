"use client";

import Link from "next/link";
import { RefObject, useEffect, useMemo, useRef, useState } from "react";
import type { ProfileOption } from "@/components/chat/ModelChip";
import { useDismiss } from "@/hooks/useDismiss";
import { Session, api } from "@/lib/api";
import { folderName, groupSessionsByDate } from "@/lib/sessions";

export function Sidebar({
  sessions,
  activeId,
  userId,
  devIdentity,
  userName,
  profiles,
  activeProfile,
  searchRef,
  onNewChat,
  onSelect,
  onDelete,
  onClearAll,
  onExport,
  onUserId,
  onSwitchProfile,
}: {
  sessions: Session[];
  activeId: string | null;
  userId: string;
  devIdentity: boolean;
  userName: string;
  profiles: ProfileOption[];
  activeProfile: string | null;
  searchRef: RefObject<HTMLInputElement | null>;
  onNewChat: () => void;
  onSelect: (sessionId: string) => void;
  onDelete: (session: Session) => void;
  onClearAll: () => void;
  onExport?: () => void;
  onUserId: (userId: string) => void;
  onSwitchProfile: (name: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);
  useDismiss(menuRef, menuOpen, () => setMenuOpen(false));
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

  const groups = useMemo(() => groupSessionsByDate(visible), [visible]);

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col overflow-hidden border-r border-white/10 bg-[#0f141b]">
      <div className="shrink-0 border-b border-white/10 p-4">
        <p className="font-display text-2xl text-orange-300">ForgeAI</p>
        <button type="button" className="btn-forge mt-4 w-full" onClick={onNewChat}>
          ＋ New chat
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
      <nav aria-label="Chats" className="min-h-0 flex-1 overflow-y-auto p-2">
        {groups.map((group) => (
          <div key={group.label} className="mb-3">
            <p className="px-3 pb-1 pt-2 text-[10px] uppercase tracking-wider text-slate-500">
              {group.label}
            </p>
            <div className="space-y-0.5">
              {group.sessions.map((session) => {
                const folder = folderName(session.project_root);
                return (
                  <div
                    key={session.session_id}
                    className={`group flex items-center gap-1 rounded-lg ${activeId === session.session_id ? "bg-orange-500/15 text-orange-200" : "text-slate-300 hover:bg-white/5"}`}
                  >
                    <button
                      type="button"
                      onClick={() => onSelect(session.session_id)}
                      className="min-w-0 flex-1 px-3 py-2 text-left"
                      aria-current={activeId === session.session_id ? "page" : undefined}
                    >
                      <span className="block truncate text-sm">{session.title}</span>
                      {folder && (
                        <span
                          className="block truncate font-mono text-[10px] text-slate-500"
                          title={session.project_root || undefined}
                        >
                          {folder}
                        </span>
                      )}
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
                );
              })}
            </div>
          </div>
        ))}
        {!sessions.length && <p className="px-3 py-2 text-xs text-slate-600">No chats yet</p>}
        {needle && !visible.length && <p className="px-3 py-2 text-xs text-slate-600">No matches</p>}
      </nav>
      <div ref={menuRef} className="relative shrink-0 border-t border-white/10 p-3">
        {menuOpen && (
          <div
            role="menu"
            className="absolute bottom-full left-3 right-3 mb-2 space-y-1 rounded-xl border border-white/10 bg-[#0f141b] p-2 shadow-2xl"
          >
            {profiles.length > 0 && (
              <div role="group" aria-label="Default profile" className="pb-1">
                <p className="px-2 pb-1 pt-1 text-[10px] uppercase tracking-wider text-slate-500">
                  Default profile
                </p>
                {profiles.map((item) => (
                  <button
                    key={item.name}
                    type="button"
                    role="menuitemradio"
                    aria-checked={item.name === activeProfile}
                    onClick={() => onSwitchProfile(item.name)}
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm text-slate-200 hover:bg-white/5"
                  >
                    <span className="w-3 shrink-0 text-orange-300">
                      {item.name === activeProfile ? "✓" : ""}
                    </span>
                    <span className="min-w-0 flex-1 truncate">{item.name}</span>
                    <span className="shrink-0 font-mono text-[10px] text-slate-500">
                      {item.provider}
                    </span>
                  </button>
                ))}
              </div>
            )}
            <Link href="/profiles" role="menuitem" className="btn-ghost flex w-full !justify-start">
              Manage profiles…
            </Link>
            <Link href="/artifacts" role="menuitem" className="btn-ghost flex w-full !justify-start">
              Artifacts
            </Link>
            <button
              type="button"
              role="menuitem"
              className="btn-ghost w-full !justify-start"
              disabled={!onExport}
              onClick={() => {
                setMenuOpen(false);
                onExport?.();
              }}
            >
              Export chat (JSON)
            </button>
            <button
              type="button"
              role="menuitem"
              className="btn-ghost w-full !justify-start text-red-200/90 hover:border-red-400/40 hover:bg-red-500/10 hover:text-red-100"
              disabled={!sessions.length}
              onClick={() => {
                setMenuOpen(false);
                onClearAll();
              }}
            >
              Clear all chats
            </button>
            {devIdentity && (
              <div className="space-y-1 border-t border-white/10 px-1 pt-2">
                <label className="block text-[10px] uppercase tracking-wider text-slate-500">
                  User id (development)
                </label>
                <input
                  className="input-forge font-mono text-xs"
                  value={userId}
                  onChange={(event) => onUserId(event.target.value)}
                />
              </div>
            )}
          </div>
        )}
        <button
          type="button"
          className="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-2 text-left text-sm text-slate-300 hover:bg-white/5"
          onClick={() => setMenuOpen((value) => !value)}
          aria-haspopup="menu"
          aria-expanded={menuOpen}
        >
          <span className="truncate">{userName}</span>
          <span className="text-xs text-slate-500">⚙ Settings</span>
        </button>
      </div>
    </aside>
  );
}
