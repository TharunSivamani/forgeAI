import { describe, expect, it } from "vitest";
import { addApproval, parseApproval, removeApproval } from "./approvals";

const payload = {
  call_id: "c1",
  tool: "write_file",
  arguments: { path: "a.txt" },
  reason: "Create a.txt",
  preview: "+x",
};

describe("parseApproval", () => {
  it("reads a well-formed event", () => {
    expect(parseApproval(payload)).toEqual(payload);
  });

  it("falls back for missing optional parts", () => {
    expect(parseApproval({ call_id: "c1", tool: "patch" })).toEqual({
      call_id: "c1",
      tool: "patch",
      arguments: {},
      reason: "Run patch",
      preview: null,
    });
    expect(parseApproval({ ...payload, preview: "" })?.preview).toBeNull();
  });

  it("rejects events without an id or tool", () => {
    expect(parseApproval({ tool: "patch" })).toBeNull();
    expect(parseApproval({ call_id: "c1" })).toBeNull();
    expect(parseApproval({ call_id: 5, tool: "patch" })).toBeNull();
  });
});

describe("addApproval / removeApproval", () => {
  const first = parseApproval(payload)!;
  const second = parseApproval({ ...payload, call_id: "c2" })!;

  it("keeps questions in order and ignores a repeated event", () => {
    const list = addApproval(addApproval([], first), second);
    expect(list.map((item) => item.call_id)).toEqual(["c1", "c2"]);
    expect(addApproval(list, first)).toBe(list);
  });

  it("drops an answered question only", () => {
    expect(removeApproval([first, second], "c1")).toEqual([second]);
    expect(removeApproval([first], "nope")).toEqual([first]);
  });
});
