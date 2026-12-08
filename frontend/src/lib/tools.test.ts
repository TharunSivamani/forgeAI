import { describe, expect, it } from "vitest";
import type { Message } from "./api";
import { extractToolActivity } from "./tools";

function msg(role: string, content: string, metadata: Message["metadata"] = {}, id = "m"): Message {
  return { message_id: id, role, content, metadata, created_at: "2026-12-08T10:00:00Z" };
}

const call = (id: string, name: string, args: object) => ({
  id,
  function: { name, arguments: JSON.stringify(args) },
});

describe("extractToolActivity", () => {
  it("joins each result with its arguments, newest first", () => {
    const messages: Message[] = [
      msg("user", "go", {}, "u1"),
      msg("assistant", "", { tool_calls: [call("c1", "calculator", { expression: "17*23" })] }, "a1"),
      msg(
        "tool",
        JSON.stringify({ success: true, output: 391 }),
        { tool: "calculator", tool_call_id: "c1", success: true },
        "t1",
      ),
      msg("assistant", "", { tool_calls: [call("c2", "search", { query: "news" })] }, "a2"),
      msg(
        "tool",
        JSON.stringify({ success: false, error: "No search results." }),
        { tool: "search", tool_call_id: "c2", success: false },
        "t2",
      ),
    ];
    const found = extractToolActivity(messages);
    expect(found.map((t) => t.name)).toEqual(["search", "calculator"]);
    expect(found[0]).toMatchObject({
      args: { query: "news" },
      success: false,
      error: "No search results.",
      output: "",
    });
    expect(found[1]).toMatchObject({ args: { expression: "17*23" }, success: true, output: "391" });
  });

  it("keeps a diff and survives non-JSON output", () => {
    const found = extractToolActivity([
      msg(
        "tool",
        JSON.stringify({ success: true, output: "ok", metadata: { diff: "+a" } }),
        { tool: "patch", tool_call_id: "x" },
        "t1",
      ),
      msg("tool", "plain text", { tool: "terminal", tool_call_id: "y", success: true }, "t2"),
    ]);
    expect(found.find((t) => t.name === "patch")?.diff).toBe("+a");
    expect(found.find((t) => t.name === "terminal")?.output).toBe("plain text");
  });

  it("is empty when no tools ran", () => {
    expect(extractToolActivity([msg("user", "hi"), msg("assistant", "hello")])).toEqual([]);
  });
});
