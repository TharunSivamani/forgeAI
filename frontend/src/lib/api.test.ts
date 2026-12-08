import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("API key handling", () => {
  it("sends the key in a header, never in a URL", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_KEY", "secret-key");
    const fetch = vi.fn(async () => new Response("{}"));
    vi.stubGlobal("fetch", fetch);
    const { api } = await import("./api");

    await api.sessions("local");

    const urls = fetch.mock.calls.map((call) => String((call as unknown[])[0]));
    expect(urls[0]).toContain("/auth/session");
    for (const url of [...urls, api.fileUrl("s", "upload", "a b.png"), api.streamUrl("s")]) {
      expect(url).not.toContain("secret-key");
    }
  });

  it("shows FastAPI error details as the message", async () => {
    vi.stubGlobal("fetch", async () => new Response('{"detail":"nope"}', { status: 409 }));
    const { api } = await import("./api");
    await expect(api.sessions()).rejects.toThrow("nope");
  });
});
