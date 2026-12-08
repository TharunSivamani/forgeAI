"use client";

import { useEffect, useRef, useState } from "react";
import { useDismiss } from "@/hooks/useDismiss";
import { folderName } from "@/lib/sessions";

function ProjectChip({
  projectRoot,
  defaultRoot,
  sandboxLabel,
  onBrowse,
  onOpenPath,
}: {
  projectRoot: string | null;
  defaultRoot: string | null;
  sandboxLabel: string;
  onBrowse: () => void;
  onOpenPath: (path: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [path, setPath] = useState("");
  const rootRef = useRef<HTMLDivElement | null>(null);
  useDismiss(rootRef, open, () => setOpen(false));

  const shown = projectRoot || defaultRoot;
  const label = folderName(shown) || "No folder";

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => {
          setPath(projectRoot || "");
          setOpen((value) => !value);
        }}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={shown || "Choose a project folder"}
        className="inline-flex max-w-[14rem] items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-2.5 py-1.5 text-xs text-slate-200 transition hover:border-white/25"
      >
        <span aria-hidden>📁</span>
        <span className="truncate font-mono">{label}</span>
        <span className="text-slate-500" aria-hidden>
          ▾
        </span>
      </button>
      {open && (
        <div
          role="dialog"
          aria-label="Project folder"
          className="absolute right-0 top-full z-50 mt-2 w-[24rem] max-w-[90vw] space-y-3 rounded-xl border border-white/10 bg-[#0f141b] p-3 shadow-2xl"
        >
          <div>
            <p className="text-[10px] uppercase tracking-wider text-slate-500">Working folder</p>
            <p className="mt-1 break-all font-mono text-xs text-slate-200">
              {shown || "None — the agent uses a scratch folder"}
            </p>
            {!projectRoot && defaultRoot && (
              <p className="mt-1 text-[11px] text-slate-500">
                Where ForgeAI was started. New chats open here.
              </p>
            )}
          </div>
          <form
            className="flex gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (path.trim()) {
                onOpenPath(path.trim());
                setOpen(false);
              }
            }}
          >
            <input
              className="input-forge font-mono text-xs"
              value={path}
              onChange={(event) => setPath(event.target.value)}
              placeholder="Paste a folder path"
              aria-label="Folder path"
            />
            <button type="submit" className="btn-ghost shrink-0" disabled={!path.trim()}>
              Open
            </button>
          </form>
          <div className="flex items-center justify-between gap-2">
            <button
              type="button"
              className="btn-ghost"
              onClick={() => {
                setOpen(false);
                onBrowse();
              }}
            >
              Browse…
            </button>
            {sandboxLabel && (
              <span
                className="truncate font-mono text-[10px] text-slate-500"
                title="Where the agent runs commands"
              >
                sandbox: {sandboxLabel}
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function EditableTitle({
  title,
  editable,
  onRename,
}: {
  title: string;
  editable: boolean;
  onRename: (title: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(title);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (editing) inputRef.current?.select();
  }, [editing]);

  function commit() {
    setEditing(false);
    const next = draft.trim();
    if (next && next !== title) onRename(next);
  }

  if (editing) {
    return (
      <input
        ref={inputRef}
        autoFocus
        className="input-forge max-w-md py-1 font-display text-lg"
        value={draft}
        maxLength={80}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key === "Enter") commit();
          if (event.key === "Escape") {
            event.stopPropagation();
            setEditing(false);
          }
        }}
        aria-label="Chat title"
      />
    );
  }
  return (
    <button
      type="button"
      disabled={!editable}
      onClick={() => {
        setDraft(title);
        setEditing(true);
      }}
      title={editable ? "Rename chat" : undefined}
      className="group flex min-w-0 items-center gap-2 rounded-md px-1 py-0.5 text-left enabled:hover:bg-white/5"
    >
      <h1 className="truncate font-display text-lg text-slate-50">{title}</h1>
      {editable && (
        <span className="text-xs text-slate-600 opacity-0 transition group-hover:opacity-100" aria-hidden>
          ✎
        </span>
      )}
    </button>
  );
}

export function TopBar({
  title,
  hasChat,
  projectRoot,
  defaultRoot,
  sandboxLabel,
  filesOpen,
  onRename,
  onBrowse,
  onOpenPath,
  onToggleFiles,
}: {
  title: string;
  hasChat: boolean;
  projectRoot: string | null;
  defaultRoot: string | null;
  sandboxLabel: string;
  filesOpen: boolean;
  onRename: (title: string) => void;
  onBrowse: () => void;
  onOpenPath: (path: string) => void;
  onToggleFiles: () => void;
}) {
  return (
    <header className="flex shrink-0 items-center justify-between gap-4 border-b border-white/10 px-6 py-3">
      <div className="min-w-0 flex-1">
        <EditableTitle title={title} editable={hasChat} onRename={onRename} />
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <ProjectChip
          projectRoot={projectRoot}
          defaultRoot={defaultRoot}
          sandboxLabel={sandboxLabel}
          onBrowse={onBrowse}
          onOpenPath={onOpenPath}
        />
        <button
          type="button"
          className="btn-ghost inline-flex h-9 w-9 items-center justify-center p-0 text-base"
          onClick={onToggleFiles}
          title={filesOpen ? "Hide side panel" : "Show side panel"}
          aria-label={filesOpen ? "Hide side panel" : "Show side panel"}
        >
          {filesOpen ? "⟩" : "⟨"}
        </button>
      </div>
    </header>
  );
}
