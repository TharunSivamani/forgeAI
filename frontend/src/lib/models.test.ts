import { describe, expect, it } from "vitest";
import {
  ModelInfo,
  bareModelId,
  contextLabel,
  contextPercent,
  deprecationStatus,
  filterModels,
  groupModels,
  pushRecent,
  resolveChatModel,
  timeAgo,
} from "./models";

function model(id: string, extra: Partial<ModelInfo> = {}): ModelInfo {
  return {
    id,
    name: id,
    owner: "OpenAI",
    kind: "chat",
    context_window: null,
    supports_tools: true,
    deprecation_date: null,
    ...extra,
  };
}

const NOW = new Date("2026-12-08T12:00:00Z");

describe("deprecationStatus", () => {
  it("separates retired, soon and fine", () => {
    expect(deprecationStatus({ deprecation_date: "2026-10-14" }, NOW)).toBe("retired");
    expect(deprecationStatus({ deprecation_date: "2027-01-15" }, NOW)).toBe("soon");
    expect(deprecationStatus({ deprecation_date: "2028-01-01" }, NOW)).toBeNull();
    expect(deprecationStatus({ deprecation_date: null }, NOW)).toBeNull();
    expect(deprecationStatus({ deprecation_date: "garbage" }, NOW)).toBeNull();
  });
});

describe("contextLabel", () => {
  it("shortens a window and returns null when unknown", () => {
    expect(contextLabel({ context_window: 200000 })).toBe("200k");
    expect(contextLabel({ context_window: 1_000_000 })).toBe("1M");
    expect(contextLabel({ context_window: null })).toBeNull();
  });
});

describe("filterModels", () => {
  const list = [
    model("gpt-6-luna-2026-09-22", { name: "GPT-6 Luna" }),
    model("claude-sonnet-5-5@default", { owner: "Anthropic" }),
    model("whisper-001", { kind: "audio" }),
  ];
  it("matches every word against id, name or owner", () => {
    expect(filterModels(list, "luna").map((m) => m.id)).toEqual(["gpt-6-luna-2026-09-22"]);
    expect(filterModels(list, "gpt luna").length).toBe(1);
    expect(filterModels(list, "anthropic sonnet").length).toBe(1);
    expect(filterModels(list, "luna sonnet")).toEqual([]);
  });
  it("returns everything for a blank query", () => {
    expect(filterModels(list, "  ")).toHaveLength(3);
  });
});

describe("groupModels", () => {
  const list = [
    model("whisper-001", { kind: "audio", supports_tools: false }),
    model("gpt-4o", { name: "GPT-4o" }),
    model("claude-x", { owner: "Anthropic", name: "Claude X" }),
    model("gpt-nano", { supports_tools: false, name: "GPT Nano" }),
    model("mystery", { owner: null }),
  ];
  it("groups by owner, with Other last", () => {
    expect(groupModels(list).map((g) => g.label)).toEqual(["Anthropic", "OpenAI", "Other"]);
  });
  it("lists tool-capable chat models before the rest, and non-chat last", () => {
    const openai = groupModels(list).find((g) => g.label === "OpenAI")!;
    expect(openai.models.map((m) => m.id)).toEqual(["gpt-4o", "gpt-nano", "whisper-001"]);
  });
  it("puts recently used models in their own group first, ignoring unknown ids", () => {
    const groups = groupModels(list, ["claude-x", "gone", "gpt-4o"]);
    expect(groups[0]).toEqual({
      label: "Recent",
      models: [list[2], list[1]],
    });
  });
});

describe("pushRecent", () => {
  it("moves a model to the front without duplicates and caps the list", () => {
    expect(pushRecent(["a", "b", "c"], "b")).toEqual(["b", "a", "c"]);
    expect(pushRecent(["a", "b", "c", "d", "e"], "z")).toEqual(["z", "a", "b", "c", "d"]);
  });
});

describe("bareModelId", () => {
  it("drops the azure prefix only", () => {
    expect(bareModelId("azure/gpt-4o")).toBe("gpt-4o");
    expect(bareModelId("gpt-4o")).toBe("gpt-4o");
    expect(bareModelId(null)).toBe("");
  });
});

describe("timeAgo", () => {
  it("describes how old a list is", () => {
    expect(timeAgo(null, NOW)).toBe("never");
    expect(timeAgo("2026-12-08T11:59:30Z", NOW)).toBe("just now");
    expect(timeAgo("2026-12-08T11:55:00Z", NOW)).toBe("5 min ago");
    expect(timeAgo("2026-12-08T09:00:00Z", NOW)).toBe("3 h ago");
    expect(timeAgo("2026-12-04T12:00:00Z", NOW)).toBe("4 d ago");
  });
});

describe("contextPercent", () => {
  it("is a bounded percentage, or null without a window", () => {
    expect(contextPercent(25_000, 200_000)).toBe(13);
    expect(contextPercent(900_000, 200_000)).toBe(100);
    expect(contextPercent(10, null)).toBeNull();
    expect(contextPercent(10, 0)).toBeNull();
  });
});

describe("resolveChatModel", () => {
  const catalog = (profile: string, ...ids: string[]) => ({
    profile,
    models: ids.map((id) => model(id)),
  });

  it("follows the profile when the chat is not pinned", () => {
    expect(
      resolveChatModel({ pinned: null, profileModel: "gpt-4o", catalog: null, activeProfile: "a" }),
    ).toEqual({ model: "gpt-4o", unavailable: null });
  });

  it("uses the pinned model when the profile offers it", () => {
    expect(
      resolveChatModel({
        pinned: "azure/claude-x",
        profileModel: "gpt-4o",
        catalog: catalog("a", "gpt-4o", "claude-x"),
        activeProfile: "a",
      }),
    ).toEqual({ model: "claude-x", unavailable: null });
  });

  it("falls back to the profile's model when the pin is not on this profile", () => {
    expect(
      resolveChatModel({
        pinned: "gpt-4o",
        profileModel: "llama3",
        catalog: catalog("ollama", "llama3", "qwen3"),
        activeProfile: "ollama",
      }),
    ).toEqual({ model: "llama3", unavailable: "gpt-4o" });
  });

  it("trusts the pin while the list belongs to another profile or is empty", () => {
    const stale = catalog("azure", "gpt-4o");
    expect(
      resolveChatModel({ pinned: "zzz", profileModel: "llama3", catalog: stale, activeProfile: "ollama" }),
    ).toEqual({ model: "zzz", unavailable: null });
    expect(
      resolveChatModel({
        pinned: "zzz",
        profileModel: "llama3",
        catalog: catalog("ollama"),
        activeProfile: "ollama",
      }),
    ).toEqual({ model: "zzz", unavailable: null });
  });
});
