"use client";

import { FormEvent, ReactNode, useEffect, useRef } from "react";

export type PendingAttachment = {
  id: string;
  file: File;
  previewUrl: string;
};

const MAX_TEXTAREA_PX = 200;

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
  modelControl,
  contextMeter,
  onInput,
  onPending,
  onError,
  onSend,
  onStop,
}: {
  input: string;
  pending: PendingAttachment[];
  busy: boolean;
  loading: boolean;
  progress: string;
  error: string;
  /** Recalled with the up arrow when the box is empty. */
  lastMessage: string;
  /** The model chip, shown on the bottom row of the box. */
  modelControl: ReactNode;
  /** How full the context window is. */
  contextMeter: ReactNode;
  onInput: (value: string) => void;
  onPending: (next: PendingAttachment[]) => void;
  onError: (message: string) => void;
  onSend: () => void;
  onStop: () => void;
}) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const textRef = useRef<HTMLTextAreaElement | null>(null);
  const canSend = Boolean(input.trim() || pending.length) && !busy && !loading;

  // Grow with the text, up to a limit, then scroll.
  useEffect(() => {
    const box = textRef.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, MAX_TEXTAREA_PX)}px`;
  }, [input]);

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
      <div className="mx-auto max-w-3xl rounded-2xl border border-white/10 bg-white/[0.03] px-3 pb-2 pt-3 focus-within:border-white/25">
        <textarea
          ref={textRef}
          rows={1}
          className="block max-h-[200px] w-full resize-none bg-transparent px-1 text-sm text-slate-100 outline-none placeholder:text-slate-500 disabled:opacity-60"
          value={input}
          onChange={(event) => onInput(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "ArrowUp" && !input && lastMessage) {
              event.preventDefault();
              onInput(lastMessage);
            } else if (
              event.key === "Enter" &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault();
              if (canSend) onSend();
            }
          }}
          placeholder="Message ForgeAI…   Enter to send, Shift+Enter for a new line"
          aria-label="Message"
          disabled={busy || loading}
        />
        <div className="mt-2 flex items-center gap-2">
          <button
            type="button"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-lg text-slate-400 transition hover:bg-white/10 hover:text-slate-100 disabled:opacity-50"
            onClick={() => fileRef.current?.click()}
            disabled={busy}
            title="Attach files (up to 2 images per prompt)"
            aria-label="Attach files"
          >
            +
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
          {modelControl}
          <span className="flex-1" />
          {contextMeter}
          {busy ? (
            <button className="btn-stop" type="button" onClick={onStop} title="Esc">
              <span className="inline-block h-2.5 w-2.5 rounded-[2px] bg-red-300" />
              Stop
            </button>
          ) : (
            <button className="btn-forge" type="submit" disabled={!canSend}>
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
