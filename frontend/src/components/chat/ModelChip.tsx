"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { useDismiss } from "@/hooks/useDismiss";
import {
  ModelCatalog,
  ModelInfo,
  bareModelId,
  contextLabel,
  deprecationStatus,
  filterModels,
  groupModels,
  timeAgo,
} from "@/lib/models";

export type ProfileOption = {
  name: string;
  provider: string;
  model?: string | null;
  base_url?: string | null;
};

function Tag({ children, tone = "dim" }: { children: React.ReactNode; tone?: "dim" | "ok" | "warn" | "bad" }) {
  const styles = {
    dim: "border-white/10 text-slate-400",
    ok: "border-emerald-400/30 text-emerald-300",
    warn: "border-amber-400/30 text-amber-300",
    bad: "border-red-400/30 text-red-300",
  };
  return (
    <span className={`shrink-0 rounded border px-1 py-px text-[10px] leading-4 ${styles[tone]}`}>
      {children}
    </span>
  );
}

function ModelRow({
  model,
  selected,
  active,
  onPick,
  onHover,
}: {
  model: ModelInfo;
  selected: boolean;
  active: boolean;
  onPick: () => void;
  onHover: () => void;
}) {
  const retired = deprecationStatus(model);
  const context = contextLabel(model);
  return (
    <button
      type="button"
      role="option"
      aria-selected={selected}
      data-active={active}
      onClick={onPick}
      onMouseMove={onHover}
      className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left ${active ? "bg-white/10" : ""} ${selected ? "text-orange-200" : "text-slate-200"}`}
    >
      <span className="w-3 shrink-0 text-orange-300">{selected ? "✓" : ""}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px]">{model.name}</span>
        {model.name !== model.id && (
          <span className="block truncate font-mono text-[10px] text-slate-500">{model.id}</span>
        )}
      </span>
      {model.kind !== "chat" && <Tag>{model.kind}</Tag>}
      {model.kind === "chat" && model.supports_tools === true && <Tag tone="ok">tools</Tag>}
      {model.kind === "chat" && model.supports_tools === false && <Tag tone="warn">no tools</Tag>}
      {retired === "retired" && <Tag tone="bad">retired</Tag>}
      {retired === "soon" && <Tag tone="warn">retiring</Tag>}
      {context && <Tag>{context}</Tag>}
    </button>
  );
}

/**
 * The model for this chat, shown as a small chip in the composer. Opens a searchable
 * list of every model the provider offers, with the profile switch at the top.
 */
export function ModelChip({
  catalog,
  loading,
  model,
  pinned,
  profiles,
  activeProfile,
  recents,
  disabled,
  unavailablePin,
  onSelectModel,
  onUseProfileModel,
  onRefresh,
}: {
  catalog: ModelCatalog | null;
  loading: boolean;
  /** The model the next reply will use. */
  model: string;
  /** True when this chat was pinned to a model rather than following the profile. */
  pinned: boolean;
  profiles: ProfileOption[];
  activeProfile: string | null;
  recents: string[];
  disabled: boolean;
  /** The model this chat is pinned to but the active profile does not offer, if any. */
  unavailablePin: string | null;
  onSelectModel: (id: string) => void;
  onUseProfileModel: () => void;
  onRefresh: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  useDismiss(rootRef, open, () => setOpen(false));

  const models = useMemo(() => catalog?.models ?? [], [catalog]);
  const current = models.find((item) => item.id === model);
  const visible = useMemo(() => filterModels(models, query), [models, query]);
  const groups = useMemo(
    () => groupModels(visible, query ? [] : recents),
    [visible, query, recents],
  );
  const flat = useMemo(() => groups.flatMap((group) => group.models), [groups]);

  useEffect(() => setCursor(0), [query, open]);
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>('[data-active="true"]')?.scrollIntoView({ block: "nearest" });
  }, [cursor, open]);

  // No saved profile and nothing configured elsewhere (such as .env): there is no model to show.
  if (!profiles.length && !model && !models.length) {
    return (
      <p className="text-[11px] text-slate-500">
        No profile yet.{" "}
        <Link href="/profiles" className="text-orange-300 hover:text-orange-200">
          Set one up
        </Link>
      </p>
    );
  }

  const retired = current ? deprecationStatus(current) : null;
  // A list fetched for another profile (a switch is still loading) says nothing yet.
  const listIsCurrent = !catalog?.profile || catalog.profile === activeProfile;
  const unknown = listIsCurrent && Boolean(model) && models.length > 0 && !current;
  const profile = profiles.find((item) => item.name === activeProfile);
  const problem = unavailablePin
    ? `This chat is pinned to ${unavailablePin}, which this profile doesn't offer. Using the profile's model instead.`
    : catalog?.error
      ? catalog.stale
        ? "Showing an older list: the last refresh failed."
        : "Could not load the model list."
      : retired === "retired"
        ? "This model has been retired by its provider."
        : unknown
          ? "This model is not in the provider's list."
          : null;

  function pick(id: string) {
    onSelectModel(id);
    setOpen(false);
    setQuery("");
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setCursor((value) => Math.min(flat.length - 1, value + 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setCursor((value) => Math.max(0, value - 1));
    } else if (event.key === "Enter" && flat[cursor]) {
      event.preventDefault();
      pick(flat[cursor].id);
    }
  }

  let rowIndex = -1;
  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        disabled={disabled}
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="listbox"
        aria-expanded={open}
        title={`${pinned ? "Model for this chat" : "Model (follows the profile)"}${activeProfile ? ` · profile ${activeProfile}` : ""}`}
        className="inline-flex max-w-[16rem] items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-2.5 py-1.5 text-xs text-slate-200 transition hover:border-white/25 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {problem && (
          <span
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${retired === "retired" || unknown || (catalog?.error && !catalog.stale) ? "bg-red-400" : "bg-amber-400"}`}
            aria-label={problem}
          />
        )}
        <span className="truncate font-mono">{current?.name || model || "Choose a model"}</span>
        <span className="text-slate-500" aria-hidden>
          ▾
        </span>
      </button>

      {open && (
        <div
          className="absolute bottom-full left-0 z-50 mb-2 flex max-h-[28rem] w-[26rem] max-w-[90vw] flex-col overflow-hidden rounded-xl border border-white/10 bg-[#0f141b] shadow-2xl"
          onKeyDown={onKeyDown}
        >
          <div className="shrink-0 space-y-2 border-b border-white/10 p-3">
            <p className="flex items-baseline gap-2 text-[11px] text-slate-500">
              <span className="w-12 shrink-0 uppercase tracking-wider">Profile</span>
              <span className="truncate font-mono text-xs text-slate-300">
                {profile
                  ? `${profile.name} · ${profile.provider}`
                  : activeProfile || `${catalog?.provider || "environment"} (from .env)`}
              </span>
              <span className="ml-auto shrink-0">
                {profiles.length ? "change in Settings" : "no saved profile"}
              </span>
            </p>
            <input
              autoFocus
              className="input-forge text-xs"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={`Search ${models.length || ""} models…`}
              aria-label="Search models"
            />
          </div>

          <div ref={listRef} role="listbox" aria-label="Models" className="min-h-0 flex-1 overflow-y-auto p-2">
            {pinned && (
              <button
                type="button"
                className="mb-2 w-full rounded-md border border-dashed border-white/15 px-2 py-1.5 text-left text-[12px] text-slate-300 hover:bg-white/5"
                onClick={() => {
                  onUseProfileModel();
                  setOpen(false);
                }}
              >
                Use the profile&apos;s model{catalog?.current_model ? ` (${bareModelId(catalog.current_model)})` : ""}
              </button>
            )}
            {groups.map((group) => (
              <div key={group.label} className="mb-2">
                <p className="px-2 pb-1 pt-1 text-[10px] uppercase tracking-wider text-slate-500">
                  {group.label}
                </p>
                {group.models.map((item) => {
                  rowIndex += 1;
                  const index = rowIndex;
                  return (
                    <ModelRow
                      key={`${group.label}-${item.id}`}
                      model={item}
                      selected={item.id === model}
                      active={index === cursor}
                      onPick={() => pick(item.id)}
                      onHover={() => setCursor(index)}
                    />
                  );
                })}
              </div>
            ))}
            {!flat.length && (
              <p className="px-2 py-4 text-center text-xs text-slate-500">
                {models.length
                  ? "No model matches your search."
                  : loading
                    ? "Loading models…"
                    : "No models available."}
              </p>
            )}
          </div>

          <div className="shrink-0 space-y-1 border-t border-white/10 px-3 py-2 text-[11px] text-slate-500">
            {(problem || catalog?.error) && (
              <p className="text-amber-300/90" role="status">
                {problem}
                {catalog?.error ? ` ${catalog.error}` : ""}
              </p>
            )}
            <div className="flex items-center justify-between gap-2">
              <span>
                {catalog ? `${catalog.count} models · updated ${timeAgo(catalog.fetched_at)}` : ""}
              </span>
              <button
                type="button"
                className="rounded px-2 py-1 text-slate-300 hover:bg-white/10 disabled:opacity-50"
                disabled={loading}
                onClick={onRefresh}
              >
                {loading ? "Refreshing…" : "Refresh"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
