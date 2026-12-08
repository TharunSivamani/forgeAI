"use client";

import Link from "next/link";
import { FormEvent, useRef } from "react";

export type PendingAttachment = {
  id: string;
  file: File;
  previewUrl: string;
};

export type ProfileOption = {
  name: string;
  provider: string;
  model?: string | null;
  base_url?: string | null;
};

const MAX_IMAGES = 2;
// Matches the server's default MAX_UPLOAD_BYTES.
const MAX_FILE_BYTES = 25 * 1024 * 1024;

export function Composer({
  input,
  pending,
  busy,
  loading,
  progress,
  error,
  lastMessage,
  profiles,
  activeProfile,
  activeModel,
  models,
  onInput,
  onPending,
  onError,
  onSend,
  onStop,
  onSwitchProfile,
  onSwitchModel,
}: {
  input: string;
  pending: PendingAttachment[];
  busy: boolean;
  loading: boolean;
  progress: string;
  error: string;
  /** Recalled with the up arrow when the box is empty. */
  lastMessage: string;
  profiles: ProfileOption[];
  activeProfile: string | null;
  activeModel: string;
  models: string[];
  onInput: (value: string) => void;
  onPending: (next: PendingAttachment[]) => void;
  onError: (message: string) => void;
  onSend: () => void;
  onStop: () => void;
  onSwitchProfile: (name: string) => void;
  onSwitchModel: (model: string) => void;
}) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const modelOptions = models.length ? models : activeModel ? [activeModel] : [];

  function addAttachments(fileList: FileList | null) {
    if (!fileList?.length) return;
    const existing = pending.filter((item) => item.file.type.startsWith("image/")).length;
    let imageSlots = Math.max(0, MAX_IMAGES - existing);
    const next: PendingAttachment[] = [];
    let skipped = 0;
    const tooLarge: string[] = [];

    Array.from(fileList).forEach((file) => {
      if (file.size > MAX_FILE_BYTES) {
        tooLarge.push(file.name);
        return;
      }
      if (file.type.startsWith("image/")) {
        if (imageSlots <= 0) {
          skipped += 1;
          return;
        }
        imageSlots -= 1;
      }
      next.push({
        id: `${file.name}-${file.size}-${Date.now()}-${Math.random()}`,
        file,
        previewUrl: URL.createObjectURL(file),
      });
    });

    const problems = [
      skipped ? `Max ${MAX_IMAGES} images per prompt (skipped ${skipped}).` : "",
      tooLarge.length ? `Over 25 MB, not attached: ${tooLarge.join(", ")}.` : "",
    ];
    onError(problems.filter(Boolean).join(" "));
    if (next.length) onPending([...pending, ...next]);
  }

  function removePending(id: string) {
    const target = pending.find((item) => item.id === id);
    if (target) URL.revokeObjectURL(target.previewUrl);
    onPending(pending.filter((item) => item.id !== id));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    onSend();
  }

  return (
    <form onSubmit={submit} className="shrink-0 border-t border-white/10 px-6 py-4">
      {pending.length > 0 && (
        <div className="mx-auto mb-3 flex max-w-3xl flex-wrap gap-2">
          {pending.map((item) => (
            <div key={item.id} className="relative">
              {item.file.type.startsWith("image/") ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={item.previewUrl}
                  alt={item.file.name}
                  className="h-20 w-20 rounded-lg border border-white/15 object-cover"
                />
              ) : (
                <div className="flex h-20 w-28 items-center justify-center rounded-lg border border-white/15 bg-white/5 px-2 text-center font-mono text-[10px]">
                  {item.file.name}
                </div>
              )}
              <button
                type="button"
                className="absolute -right-1 -top-1 rounded-full bg-black/80 px-1.5 text-[10px] text-white"
                onClick={() => removePending(item.id)}
                aria-label={`Remove ${item.file.name}`}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}
      <div className="mx-auto max-w-3xl space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          {profiles.length > 0 ? (
            <>
              <select
                className="input-forge max-w-[11rem] font-mono text-xs"
                value={activeProfile || ""}
                disabled={busy}
                onChange={(event) => onSwitchProfile(event.target.value)}
                title="LLM profile"
              >
                {profiles.map((item) => (
                  <option key={item.name} value={item.name}>
                    {item.name} · {item.provider}
                  </option>
                ))}
              </select>
              <select
                className="input-forge min-w-0 flex-1 font-mono text-xs"
                value={activeModel}
                disabled={busy || !models.length}
                onChange={(event) => onSwitchModel(event.target.value)}
                title="Model for the next reply"
              >
                {modelOptions.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </>
          ) : (
            <p className="text-[11px] text-slate-500">
              No profile yet.{" "}
              <Link href="/profiles" className="text-orange-300 hover:text-orange-200">
                Set one up
              </Link>
            </p>
          )}
        </div>
        <div className="flex items-end gap-2">
          <button
            type="button"
            className="btn-ghost"
            onClick={() => fileRef.current?.click()}
            disabled={busy}
            title="Up to 2 images per prompt"
          >
            Attach
          </button>
          <input
            ref={fileRef}
            type="file"
            accept="image/*,.png,.jpg,.jpeg,.gif,.webp,.pdf,.txt,.md"
            multiple
            className="hidden"
            onChange={(event) => {
              addAttachments(event.target.files);
              event.target.value = "";
            }}
          />
          <input
            className="input-forge"
            value={input}
            onChange={(event) => onInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "ArrowUp" && !input && lastMessage) {
                event.preventDefault();
                onInput(lastMessage);
              }
            }}
            placeholder="Message ForgeAI…  (↑ recalls your last message)"
            aria-label="Message"
            disabled={busy || loading}
          />
          {busy ? (
            <button className="btn-stop" type="button" onClick={onStop} title="Esc">
              <span className="inline-block h-2.5 w-2.5 rounded-[2px] bg-red-300" />
              Stop
            </button>
          ) : (
            <button className="btn-forge" type="submit" disabled={!input.trim() && !pending.length}>
              Send
            </button>
          )}
        </div>
      </div>
      {progress && (
        <p role="status" className="mx-auto mt-2 max-w-3xl text-xs text-slate-400">
          {progress}
        </p>
      )}
      {error && (
        <p role="alert" className="mx-auto mt-2 max-w-3xl text-sm text-red-300">
          {error}
        </p>
      )}
    </form>
  );
}
