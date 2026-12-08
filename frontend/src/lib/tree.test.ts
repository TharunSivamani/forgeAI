import { describe, expect, it } from "vitest";
import type { ProjectTreeEntry } from "./api";
import { ROOT, TreeRow, fileKind, flattenTree, parentPath, treeKeyAction } from "./tree";

const dir = (path: string): ProjectTreeEntry => ({ name: path.split("/").pop()!, path, type: "dir" });
const file = (path: string): ProjectTreeEntry => ({ name: path.split("/").pop()!, path, type: "file" });

const CHILDREN: Record<string, ProjectTreeEntry[]> = {
  [ROOT]: [dir("src"), dir("docs"), file("README.md")],
  src: [dir("src/deep"), file("src/app.py")],
  "src/deep": [file("src/deep/x.py")],
};

const paths = (rows: TreeRow[]) => rows.map((row) => row.entry.path);

describe("flattenTree", () => {
  it("shows only the top level while everything is closed", () => {
    expect(paths(flattenTree(CHILDREN, new Set()))).toEqual(["src", "docs", "README.md"]);
  });

  it("nests the children of open folders, with their depth", () => {
    const rows = flattenTree(CHILDREN, new Set(["src", "src/deep"]));
    expect(rows.map((row) => `${row.depth}:${row.entry.path}`)).toEqual([
      "0:src",
      "1:src/deep",
      "2:src/deep/x.py",
      "1:src/app.py",
      "0:docs",
      "0:README.md",
    ]);
  });

  it("ignores an open folder whose children have not loaded yet", () => {
    expect(paths(flattenTree(CHILDREN, new Set(["docs"])))).toEqual(["src", "docs", "README.md"]);
  });
});

describe("parentPath", () => {
  it("returns the folder above, or the root", () => {
    expect(parentPath("src/deep/x.py")).toBe("src/deep");
    expect(parentPath("src")).toBe(ROOT);
  });
});

describe("fileKind", () => {
  it("groups by extension, case-insensitively", () => {
    expect(fileKind("app.py")).toBe("python");
    expect(fileKind("Page.TSX")).toBe("script");
    expect(fileKind("notes.md")).toBe("doc");
    expect(fileKind("data.json")).toBe("data");
    expect(fileKind("Makefile")).toBe("other");
    expect(fileKind(".env")).toBe("other");
    expect(fileKind("archive.unknownext")).toBe("other");
  });
});

describe("treeKeyAction", () => {
  const open = new Set(["src"]);
  const rows = flattenTree(CHILDREN, open); // src, src/deep, src/app.py, docs, README.md

  it("moves with the arrow keys and stays inside the list", () => {
    expect(treeKeyAction("ArrowDown", rows, "src", open)).toEqual({ type: "focus", path: "src/deep" });
    expect(treeKeyAction("ArrowUp", rows, "src", open)).toEqual({ type: "focus", path: "src" });
    expect(treeKeyAction("End", rows, "src", open)).toEqual({ type: "focus", path: "README.md" });
    expect(treeKeyAction("Home", rows, "README.md", open)).toEqual({ type: "focus", path: "src" });
  });

  it("opens a closed folder, then steps into it", () => {
    expect(treeKeyAction("ArrowRight", rows, "docs", open)).toEqual({
      type: "toggle",
      path: "docs",
      open: true,
    });
    expect(treeKeyAction("ArrowRight", rows, "src", open)).toEqual({ type: "focus", path: "src/deep" });
    expect(treeKeyAction("ArrowRight", rows, "README.md", open)).toBeNull();
  });

  it("closes an open folder, otherwise jumps to the parent", () => {
    expect(treeKeyAction("ArrowLeft", rows, "src", open)).toEqual({
      type: "toggle",
      path: "src",
      open: false,
    });
    expect(treeKeyAction("ArrowLeft", rows, "src/app.py", open)).toEqual({ type: "focus", path: "src" });
    expect(treeKeyAction("ArrowLeft", rows, "README.md", open)).toBeNull();
  });

  it("Enter toggles a folder and opens a file", () => {
    expect(treeKeyAction("Enter", rows, "docs", open)).toEqual({ type: "toggle", path: "docs", open: true });
    expect(treeKeyAction("Enter", rows, "src/app.py", open)).toEqual({ type: "open", path: "src/app.py" });
  });

  it("does nothing for other keys or an empty tree", () => {
    expect(treeKeyAction("x", rows, "src", open)).toBeNull();
    expect(treeKeyAction("ArrowDown", [], null, open)).toBeNull();
  });
});
