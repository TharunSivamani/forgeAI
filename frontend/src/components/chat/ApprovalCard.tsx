"use client";

import { useEffect, useRef, useState } from "react";
import { DiffView } from "@/components/ToolCard";
import { useDismiss } from "@/hooks/useDismiss";
import { PendingApproval } from "@/lib/approvals";

// The menu is about 150px tall and the composer takes about 120px below the transcript.
const MENU_ROOM = 300;

export type ApprovalAnswer = { allow: boolean; scope?: "once" | "chat" };

/** The agent is waiting: shows what it wants to change and takes the user's answer. */
export function ApprovalCard({
  approval,
  onAnswer,
}: {
  approval: PendingApproval;
  onAnswer: (answer: ApprovalAnswer) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [menuUp, setMenuUp] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  useDismiss(menuRef, menuOpen, () => setMenuOpen(false));

  // It may appear below the fold, and nothing moves until it is answered.
  useEffect(() => {
    rootRef.current?.scrollIntoView({ block: "nearest" });
  }, []);

  async function answer(next: ApprovalAnswer) {
    setMenuOpen(false);
    setBusy(true);
    try {
      await onAnswer(next);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      ref={rootRef}
      role="group"
      aria-label={`Approval needed for ${approval.tool}`}
      className="rounded-xl border border-amber-400/40 bg-amber-500/10 p-3 text-slate-100"
    >
      <p className="text-[11px] uppercase tracking-wider text-amber-300">
        Approval needed · <span className="font-mono normal-case">{approval.tool}</span>
      </p>
      <p className="mt-1 text-sm">{approval.reason}</p>
      {approval.preview && <DiffView diff={approval.preview} />}
      <div className="mt-4 flex items-center gap-2">
        <div ref={menuRef} className="relative flex">
          <button
            type="button"
            className="btn-forge rounded-r-none py-2 pl-4 pr-3 text-sm"
            disabled={busy}
            onClick={() => void answer({ allow: true, scope: "once" })}
          >
            Allow
          </button>
          <button
            type="button"
            className="btn-forge rounded-l-none border-l border-steel-950/30 px-2.5 py-2"
            disabled={busy}
            aria-label="More ways to allow"
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={(event) => {
              // Near the bottom the composer would cover the menu, so open it upward there.
              const room = window.innerHeight - event.currentTarget.getBoundingClientRect().bottom;
              setMenuUp(room < MENU_ROOM);
              setMenuOpen((value) => !value);
            }}
          >
            <svg
              viewBox="0 0 12 12"
              className={`h-3 w-3 transition-transform ${menuOpen ? "rotate-180" : ""}`}
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M2.5 4.5 6 8l3.5-3.5" />
            </svg>
          </button>
          {menuOpen && (
            <div
              role="menu"
              className={`absolute left-0 z-20 w-72 ${menuUp ? "bottom-full mb-1.5" : "top-full mt-1.5"} rounded-xl border border-steel-700 bg-steel-900 p-1.5 shadow-xl shadow-black/40`}
            >
              <MenuItem
                title="Allow once"
                hint="Just this one change"
                onSelect={() => void answer({ allow: true, scope: "once" })}
              />
              <MenuItem
                title="Allow for this chat"
                hint={`Stop asking about ${approval.tool} in this chat`}
                onSelect={() => void answer({ allow: true, scope: "chat" })}
              />
            </div>
          )}
        </div>
        <button
          type="button"
          className="btn-stop py-2 text-sm"
          disabled={busy}
          onClick={() => void answer({ allow: false })}
        >
          Deny
        </button>
      </div>
    </div>
  );
}

function MenuItem({
  title,
  hint,
  onSelect,
}: {
  title: string;
  hint: string;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      role="menuitem"
      className="block w-full rounded-lg px-3 py-2 text-left transition hover:bg-steel-800 focus-visible:bg-steel-800 focus-visible:outline-none"
      onClick={onSelect}
    >
      <span className="block text-sm text-steel-100">{title}</span>
      <span className="mt-0.5 block text-xs text-steel-400">{hint}</span>
    </button>
  );
}
