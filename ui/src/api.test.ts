import { describe, expect, it, vi, afterEach } from "vitest";
import { ApiError, getState, postTask, createOffice, validateTask } from "./api";

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: status < 400, status, json: async () => body })));
}
afterEach(() => vi.unstubAllGlobals());

describe("api", () => {
  it("returns parsed json on success", async () => {
    mockFetch(200, { agents: {}, tasks: {} });
    expect((await getState("o1")).agents).toEqual({});
    expect((fetch as any).mock.calls[0][0]).toBe("/api/state?office=o1");
  });
  it("surfaces the server's error message", async () => {
    mockFetch(400, { error: "project folder is not a directory: /x" });
    await expect(createOffice("a", "software", "/x")).rejects.toThrow("project folder is not a directory: /x");
  });
  it("turns a network failure into a readable message", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("fetch failed"); }));
    await expect(getState("o1")).rejects.toThrow(/cannot reach the office server/i);
  });
  it("blocks empty and oversized tasks before any request", async () => {
    vi.stubGlobal("fetch", vi.fn());
    await expect(postTask("o1", "auto", "   ")).rejects.toBeInstanceOf(ApiError);
    await expect(postTask("o1", "auto", "x".repeat(4001))).rejects.toThrow(/4000/);
    expect(fetch).not.toHaveBeenCalled();
    expect(validateTask("ok")).toBeNull();
  });
});
