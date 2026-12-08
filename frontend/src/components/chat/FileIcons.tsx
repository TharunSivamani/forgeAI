import type { FileKind } from "@/lib/tree";

const KIND_COLOR: Record<FileKind, string> = {
  python: "text-sky-300",
  script: "text-yellow-300",
  markup: "text-orange-300",
  style: "text-purple-300",
  data: "text-amber-200",
  doc: "text-slate-300",
  image: "text-emerald-300",
  shell: "text-green-300",
  other: "text-slate-500",
};

export function Chevron({ open }: { open: boolean }) {
  return (
    <svg
      width="12"
      height="12"
      viewBox="0 0 12 12"
      aria-hidden
      className={`shrink-0 text-slate-400 transition-transform duration-100 ${open ? "rotate-90" : ""}`}
    >
      <path d="M4 2.5 8 6l-4 3.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function FolderIcon({ open }: { open: boolean }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden className="shrink-0 text-sky-200/80">
      {open ? (
        <path d="M1.5 4.5a1 1 0 0 1 1-1h3.2l1.3 1.5h6.5a1 1 0 0 1 1 1V6H4.2a1 1 0 0 0-.95.7L1.5 11.5z M3.6 7h11a.5.5 0 0 1 .47.67l-1.6 4.5a1 1 0 0 1-.94.66H2.2" fill="currentColor" fillOpacity="0.85" />
      ) : (
        <path d="M1.5 4.5a1 1 0 0 1 1-1h3.2L7 5h6.5a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1z" fill="currentColor" fillOpacity="0.85" />
      )}
    </svg>
  );
}

export function FileIcon({ kind }: { kind: FileKind }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden className={`shrink-0 ${KIND_COLOR[kind]}`}>
      <path
        d="M4 1.5h5l3.5 3.5v9a.5.5 0 0 1-.5.5H4a.5.5 0 0 1-.5-.5V2a.5.5 0 0 1 .5-.5z M9 1.5V5h3.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.2"
        strokeLinejoin="round"
      />
    </svg>
  );
}
