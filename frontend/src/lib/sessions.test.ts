import { describe, expect, it } from "vitest";
import type { Session } from "./api";
import { folderName, groupSessionsByDate } from "./sessions";

function session(id: string, updated_at: string): Session {
  return { session_id: id, user_id: "u", title: id, updated_at };
}

describe("folderName", () => {
  it("takes the last folder for either separator", () => {
    expect(folderName("/Users/me/work/billing-api")).toBe("billing-api");
    expect(folderName("C:\\Users\\me\\billing-api\\")).toBe("billing-api");
    expect(folderName("/")).toBe("/");
    expect(folderName(null)).toBeNull();
    expect(folderName("")).toBeNull();
  });
});

describe("groupSessionsByDate", () => {
  const now = new Date(2026, 11, 8, 15, 0, 0); // local time, 8 Dec 2026
  const at = (daysAgo: number) => new Date(2026, 11, 8 - daysAgo, 9, 0, 0).toISOString();

  it("buckets by calendar day and keeps order inside a bucket", () => {
    const groups = groupSessionsByDate(
      [
        session("a", at(0)),
        session("b", at(0)),
        session("c", at(1)),
        session("d", at(5)),
        session("e", at(30)),
      ],
      now,
    );
    expect(groups.map((g) => g.label)).toEqual(["Today", "Yesterday", "Previous 7 days", "Older"]);
    expect(groups[0].sessions.map((s) => s.session_id)).toEqual(["a", "b"]);
  });

  it("omits empty buckets and treats a missing date as old", () => {
    const groups = groupSessionsByDate(
      [session("a", at(0)), { session_id: "x", user_id: "u", title: "x" }],
      now,
    );
    expect(groups.map((g) => g.label)).toEqual(["Today", "Older"]);
  });
});
