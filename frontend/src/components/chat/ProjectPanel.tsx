"use client";

import { useState } from "react";
import { ActivityList } from "@/components/chat/ActivityList";
import { FileTree } from "@/components/chat/FileTree";
import { formatBytes } from "@/lib/format";
import { ToolActivity } from "@/lib/tools";

export type SessionFiles = {
  uploads: Array<{ name: string; size: number }>;
  artifacts: Array<{ name: string; size: number }>;
  workspace: Array<{ name: string; size: number }>;
};

export function ProjectPanel({
  open,
  sessionId,
  userId,
  projectRoot,
  treeVersion,
  selectedPath,
  files,
  activity,
  onToggle,
  onPreview,
}: {
  open: boolean;
  sessionId: string | null;
  userId: string;
  projectRoot: string | null;
  /** Bump to re-read the open folders. */
  treeVersion: number;
  selectedPath: string | null;
  files: SessionFiles | null;
  activity: ToolActivity[];
  onToggle: (open: boolean) => void;
  onPreview: (path: string) => void;
}) {
  const [tab, setTab] = useState<"files" | "activity">("files");
  return (
    <>
      {open && (
        // Below the wide layout the panel floats over the chat; clicking outside closes it.
        <div
          aria-hidden
          className="fixed inset-0 z-30 bg-black/50 xl:hidden"
          onClick={() => onToggle(false)}
        />
      )}
      <aside
      aria-label="Project files"
      // Wide screens: a column. Narrower: a drawer over the chat, opened from the header.
      className={`h-full shrink-0 flex-col overflow-hidden border-l border-white/10 bg-[#0f141b] transition-[width] duration-200 xl:static xl:flex ${open ? "fixed inset-y-0 right-0 z-40 flex w-72 shadow-2xl xl:shadow-none" : "hidden w-10"}`}
    >
      {open ? (
        <>
          <div className="flex shrink-0 items-center justify-between border-b border-white/10 p-4">
            <div role="tablist" aria-label="Side panel" className="flex gap-1">
              {(["files", "activity"] as const).map((name) => (
                <button
                  key={name}
                  type="button"
                  role="tab"
                  aria-selected={tab === name}
                  onClick={() => setTab(name)}
                  className={`rounded-md px-2.5 py-1 text-xs capitalize ${tab === name ? "bg-white/10 text-slate-50" : "text-slate-400 hover:bg-white/5"}`}
                >
                  {name}
                  {name === "activity" && activity.length > 0 && (
                    <span className="ml-1 text-[10px] text-slate-500">{activity.length}</span>
                  )}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-1">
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
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-2 text-xs text-slate-300">
            {tab === "activity" && <ActivityList items={activity} />}
            {tab === "files" &&
              (projectRoot ? (
                <FileTree
                  sessionId={sessionId}
                  userId={userId}
                  projectRoot={projectRoot}
                  version={treeVersion}
                  selectedPath={selectedPath}
                  onOpenFile={onPreview}
                />
              ) : (
                <p className="text-slate-500">Browse for a folder to inspect its tree here.</p>
              ))}
            {tab === "files" && (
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
            )}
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
    </>
  );
}
