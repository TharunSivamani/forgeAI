import type { ProjectTreeEntry } from "./api";

export const ROOT = ".";

export type TreeRow = { entry: ProjectTreeEntry; depth: number };

/** The rows to draw: each loaded folder's children, nested under the folders that are open. */
export function flattenTree(
  children: Record<string, ProjectTreeEntry[]>,
  expanded: ReadonlySet<string>,
  dir: string = ROOT,
  depth = 0,
): TreeRow[] {
  const rows: TreeRow[] = [];
  for (const entry of children[dir] ?? []) {
    rows.push({ entry, depth });
    if (entry.type === "dir" && expanded.has(entry.path)) {
      rows.push(...flattenTree(children, expanded, entry.path, depth + 1));
    }
  }
  return rows;
}

/** "src/app/main.py" -> "src/app"; a top-level entry's parent is the root. */
export function parentPath(path: string): string {
  const index = path.lastIndexOf("/");
  return index === -1 ? ROOT : path.slice(0, index);
}

export type FileKind =
  | "python"
  | "script"
  | "markup"
  | "style"
  | "data"
  | "doc"
  | "image"
  | "shell"
  | "other";

const KINDS: Record<string, FileKind> = {
  py: "python",
  js: "script",
  jsx: "script",
  ts: "script",
  tsx: "script",
  mjs: "script",
  html: "markup",
  htm: "markup",
  xml: "markup",
  css: "style",
  scss: "style",
  json: "data",
  yml: "data",
  yaml: "data",
  toml: "data",
  csv: "data",
  md: "doc",
  txt: "doc",
  rst: "doc",
  pdf: "doc",
  png: "image",
  jpg: "image",
  jpeg: "image",
  gif: "image",
  webp: "image",
  svg: "image",
  sh: "shell",
  bash: "shell",
  zsh: "shell",
};

export function fileKind(name: string): FileKind {
  const dot = name.lastIndexOf(".");
  if (dot <= 0) return "other";
  return KINDS[name.slice(dot + 1).toLowerCase()] ?? "other";
}

export type TreeAction =
  | { type: "focus"; path: string }
  | { type: "toggle"; path: string; open: boolean }
  | { type: "open"; path: string }
  | null;

/** What a key press does in the explorer, as in VS Code's file tree. */
export function treeKeyAction(
  key: string,
  rows: TreeRow[],
  focusPath: string | null,
  expanded: ReadonlySet<string>,
): TreeAction {
  if (!rows.length) return null;
  const at = Math.max(0, rows.findIndex((row) => row.entry.path === focusPath));
  const row = rows[at];
  const isDir = row.entry.type === "dir";
  const open = isDir && expanded.has(row.entry.path);
  const go = (index: number): TreeAction => ({
    type: "focus",
    path: rows[Math.min(rows.length - 1, Math.max(0, index))].entry.path,
  });

  switch (key) {
    case "ArrowDown":
      return go(at + 1);
    case "ArrowUp":
      return go(at - 1);
    case "Home":
      return go(0);
    case "End":
      return go(rows.length - 1);
    case "ArrowRight":
      if (isDir && !open) return { type: "toggle", path: row.entry.path, open: true };
      if (open && rows[at + 1]?.depth > row.depth) return go(at + 1);
      return null;
    case "ArrowLeft": {
      if (open) return { type: "toggle", path: row.entry.path, open: false };
      for (let i = at - 1; i >= 0; i--) {
        if (rows[i].depth < row.depth) return go(i);
      }
      return null;
    }
    case "Enter":
    case " ":
      return isDir
        ? { type: "toggle", path: row.entry.path, open: !open }
        : { type: "open", path: row.entry.path };
    default:
      return null;
  }
}
