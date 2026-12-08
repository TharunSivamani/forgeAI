import { describe, expect, it } from "vitest";
import { formatBytes, formatTokens } from "./format";

describe("formatBytes", () => {
  it("picks a unit up to GB", () => {
    expect(formatBytes(512)).toBe("512B");
    expect(formatBytes(2048)).toBe("2.0KB");
    expect(formatBytes(5 * 1024 ** 2)).toBe("5.0MB");
    expect(formatBytes(3 * 1024 ** 3)).toBe("3.0GB");
  });
});

describe("formatTokens", () => {
  it("shortens large counts", () => {
    expect(formatTokens(999)).toBe("999");
    expect(formatTokens(2600)).toBe("2.6k");
    expect(formatTokens(1_500_000)).toBe("1.5M");
    expect(formatTokens(undefined)).toBe("0");
  });
});
