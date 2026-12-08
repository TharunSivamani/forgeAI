"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chevron, FileIcon, FolderIcon } from "@/components/chat/FileIcons";
import { ProjectTreeEntry, api } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import { folderName } from "@/lib/sessions";
import { ROOT, fileKind, flattenTree, treeKeyAction } from "@/lib/tree";

const INDENT_PX = 12;
const BASE_PX = 8;

/**
 * A file explorer for the chat's project folder, like VS Code's: folders open on click and
 * load their contents then, files open a preview, and the arrow keys work.
 */
export function FileTree({
  sessionId,
  userId,
  projectRoot,
  version,
  selectedPath,
  onOpenFile,
}: {
  sessionId: string | null;
  userId: string;
  projectRoot: string;
  /** Bump to re-read every open folder, for example after the agent wrote files. */
  version: number;
  selectedPath: string | null;
  onOpenFile: (path: string) => void;
}) {
  const [children, setChildren] = useState<Record<string, ProjectTreeEntry[]>>({});
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState<Set<string>>(new Set());
  const [cut, setCut] = useState<Set<string>>(new Set());
  const [error, setError] = useState("");
  const [focusPath, setFocusPath] = useState<string | null>(null);
  // Answers that arrive after the chat or folder changed must be dropped.
  const generation = useRef(0);
  const expandedRef = useRef(expanded);
  expandedRef.current = expanded;

  const load = useCallback(
    async (dir: string) => {
      if (!sessionId) return;
      const mine = generation.current;
      setLoading((prev) => new Set(prev).add(dir));
      try {
        const result = await api.projectTree(sessionId, dir, 0, userId);
        if (mine !== generation.current) return;
        setChildren((prev) => ({ ...prev, [dir]: result.entries }));
        setCut((prev) => {
          const next = new Set(prev);
          if (result.truncated) next.add(dir);
          else next.delete(dir);
          return next;
        });
        setError("");
      } catch (err) {
        if (mine === generation.current) {
          setError(err instanceof Error ? err.message : "Could not read the folder");
        }
      } finally {
        if (mine === generation.current) {
          setLoading((prev) => {
            const next = new Set(prev);
            next.delete(dir);
            return next;
          });
        }
      }
    },
    [sessionId, userId],
  );

  const reloadOpen = useCallback(() => {
    void load(ROOT);
    expandedRef.current.forEach((dir) => void load(dir));
  }, [load]);

  // A different chat or folder: start from a closed tree.
  useEffect(() => {
    generation.current += 1;
    setChildren({});
    setExpanded(new Set());
    setLoading(new Set());
    setCut(new Set());
    setFocusPath(null);
    setError("");
    void load(ROOT);
  }, [sessionId, projectRoot, load]);

  // The agent changed files: refresh what is open.
  const lastVersion = useRef(version);
  useEffect(() => {
    if (lastVersion.current === version) return;
    lastVersion.current = version;
    reloadOpen();
  }, [version, reloadOpen]);

  const rows = useMemo(() => flattenTree(children, expanded), [children, expanded]);

  function setOpen(path: string, open: boolean) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (open) next.add(path);
      else next.delete(path);
      return next;
    });
    if (open && !children[path]) void load(path);
  }

  function activate(entry: ProjectTreeEntry) {
    setFocusPath(entry.path);
    if (entry.type === "dir") setOpen(entry.path, !expanded.has(entry.path));
    else onOpenFile(entry.path);
  }

  function onKeyDown(event: React.KeyboardEvent) {
    const action = treeKeyAction(event.key, rows, focusPath, expanded);
    if (!action) return;
    event.preventDefault();
    if (action.type === "focus") setFocusPath(action.path);
    else if (action.type === "toggle") {
      setFocusPath(action.path);
      setOpen(action.path, action.open);
    } else {
      setFocusPath(action.path);
      onOpenFile(action.path);
    }
  }

  const rowId = (path: string) => `tree-${path.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
  useEffect(() => {
    if (focusPath) document.getElementById(rowId(focusPath))?.scrollIntoView({ block: "nearest" });
  }, [focusPath]);

  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-2 px-2">
        <p
          className="truncate text-[11px] font-semibold uppercase tracking-wider text-slate-400"
          title={projectRoot}
        >
          {folderName(projectRoot)}
        </p>
        <div className="flex shrink-0 items-center">
          <button
            type="button"
            className="rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-white/10 hover:text-slate-100"
            onClick={reloadOpen}
            title="Refresh"
            aria-label="Refresh files"
          >
            ↻
          </button>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-white/10 hover:text-slate-100"
            onClick={() => setExpanded(new Set())}
            disabled={!expanded.size}
            title="Collapse all folders"
            aria-label="Collapse all folders"
          >
            ⊟
          </button>
        </div>
      </div>

      <div
        role="tree"
        aria-label="Project files"
        tabIndex={0}
        onKeyDown={onKeyDown}
        aria-activedescendant={focusPath ? rowId(focusPath) : undefined}
        className="rounded-md outline-none focus-visible:ring-1 focus-visible:ring-orange-400/40"
      >
        {rows.map(({ entry, depth }) => {
          const isDir = entry.type === "dir";
          const open = isDir && expanded.has(entry.path);
          const selected = !isDir && entry.path === selectedPath;
          const focused = entry.path === focusPath;
          return (
            <div
              key={entry.path}
              id={rowId(entry.path)}
              role="treeitem"
              aria-level={depth + 1}
              aria-expanded={isDir ? open : undefined}
              aria-selected={selected}
              title={entry.size != null ? `${entry.path} · ${formatBytes(entry.size)}` : entry.path}
              onClick={() => activate(entry)}
              style={{ paddingLeft: BASE_PX + depth * INDENT_PX }}
              className={`relative flex h-6 cursor-pointer items-center gap-1.5 pr-2 text-[13px] ${selected ? "bg-orange-500/20 text-orange-100" : focused ? "bg-white/10 text-slate-100" : "text-slate-300 hover:bg-white/5"}`}
            >
              {Array.from({ length: depth }, (_, level) => (
                <span
                  key={level}
                  aria-hidden
                  className="pointer-events-none absolute inset-y-0 border-l border-white/10"
                  style={{ left: BASE_PX + level * INDENT_PX + 6 }}
                />
              ))}
              {isDir ? <Chevron open={open} /> : <span className="w-3 shrink-0" />}
              {isDir ? <FolderIcon open={open} /> : <FileIcon kind={fileKind(entry.name)} />}
              <span className="min-w-0 flex-1 truncate">{entry.name}</span>
              {loading.has(entry.path) && (
                <span className="text-[10px] text-slate-500" aria-label="Loading">
                  …
                </span>
              )}
            </div>
          );
        })}
        {!rows.length && !loading.has(ROOT) && !error && (
          <p className="px-2 py-1 text-xs text-slate-600">
            No files yet. They appear here when the agent writes them.
          </p>
        )}
        {loading.has(ROOT) && !rows.length && (
          <p className="px-2 py-1 text-xs text-slate-600">Loading…</p>
        )}
      </div>

      {error && (
        <p role="alert" className="mt-1 px-2 text-xs text-red-300">
          {error}
        </p>
      )}
      {cut.size > 0 && (
        <p className="mt-1 px-2 text-[11px] text-amber-300/80">
          A folder has too many entries, so only the first ones are shown.
        </p>
      )}
    </div>
  );
}
