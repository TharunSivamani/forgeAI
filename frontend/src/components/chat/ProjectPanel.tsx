"use client";

import { ProjectTreeEntry } from "@/lib/api";
import { formatBytes } from "@/lib/format";

export type SessionFiles = {
  uploads: Array<{ name: string; size: number }>;
  artifacts: Array<{ name: string; size: number }>;
  workspace: Array<{ name: string; size: number }>;
};

export function ProjectPanel({
  open,
  projectRoot,
  tree,
  files,
  onToggle,
  onRefresh,
  onPreview,
}: {
  open: boolean;
  projectRoot: string | null;
  tree: ProjectTreeEntry[];
  files: SessionFiles | null;
  onToggle: (open: boolean) => void;
  onRefresh?: () => void;
  onPreview: (path: string) => void;
}) {
  return (
    <aside
      aria-label="Project files"
      // Wide screens: a column. Narrower: a drawer over the chat, opened from the header.
      className={`h-full shrink-0 flex-col overflow-hidden border-l border-white/10 bg-[#0f141b] transition-[width] duration-200 xl:static xl:flex ${open ? "fixed inset-y-0 right-0 z-40 flex w-72 shadow-2xl xl:shadow-none" : "hidden w-10"}`}
    >
      {open ? (
        <>
          <div className="flex shrink-0 items-center justify-between border-b border-white/10 p-4">
            <p className="text-sm font-medium">Project</p>
            <div className="flex items-center gap-1">
              {onRefresh && projectRoot && (
                <button
                  type="button"
                  className="rounded px-2 py-1 text-[11px] text-slate-400 hover:bg-white/5 hover:text-slate-200"
                  onClick={onRefresh}
                  title="Refresh tree"
                >
                  Refresh
                </button>
              )}
              <button
                type="button"
                className="rounded px-2 py-1 text-xs text-slate-400 hover:bg-white/5"
                onClick={() => onToggle(false)}
                aria-label="Close project panel"
              >
                ⟩
              </button>
            </div>
          </div>
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4 text-xs text-slate-300">
            {projectRoot ? (
              <div>
                <p className="mb-2 truncate font-mono text-[10px] text-slate-500" title={projectRoot}>
                  {projectRoot}
                </p>
                <div className="space-y-0.5">
                  {tree.map((entry) => (
                    <button
                      key={entry.path}
                      type="button"
                      className={`flex w-full items-center gap-2 rounded px-1.5 py-1 text-left font-mono hover:bg-white/5 ${entry.type === "dir" ? "text-slate-400" : "text-slate-200"}`}
                      onClick={() => {
                        if (entry.type === "file") onPreview(entry.path);
                      }}
                      title={entry.path}
                    >
                      <span className="w-3 shrink-0 text-slate-600">
                        {entry.type === "dir" ? "▸" : "·"}
                      </span>
                      <span className="truncate">
                        {"  ".repeat(Math.max(0, entry.path.split(/[/\\]/).length - 1))}
                        {entry.name}
                      </span>
                    </button>
                  ))}
                  {!tree.length && (
                    <p className="text-slate-600">
                      No files yet — they appear here when the agent writes them.
                    </p>
                  )}
                </div>
              </div>
            ) : (
              <p className="text-slate-500">Browse for a folder to inspect its tree here.</p>
            )}
            <div>
              <p className="mb-2 uppercase tracking-wide text-slate-500">session files</p>
              {(["uploads", "workspace", "artifacts"] as const).map((kind) => (
                <div key={kind} className="mb-3">
                  <p className="mb-1 text-[10px] uppercase tracking-wide text-slate-600">{kind}</p>
                  <div className="space-y-1">
                    {(files?.[kind] || []).map((item) => (
                      <p key={`${kind}-${item.name}`} className="truncate font-mono">
                        {item.name} ({formatBytes(item.size)})
                      </p>
                    ))}
                    {!files?.[kind]?.length && <p className="text-slate-700">Empty</p>}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </>
      ) : (
        <button
          type="button"
          className="flex h-full w-full items-start justify-center pt-4 text-xs text-slate-400 hover:bg-white/5"
          onClick={() => onToggle(true)}
          title="Expand project panel"
          aria-label="Expand project panel"
        >
          ⟨
        </button>
      )}
    </aside>
  );
}
