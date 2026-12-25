import { describe, expect, it } from "vitest";
import { buildThread, splitAttachments } from "./thread";
import type { Snapshot } from "./api";

const snap = (tasks: any[]): Snapshot => ({
  agents: {},
  tasks: Object.fromEntries(tasks.map((t) => [t.id, t])),
  layout: { office: { id: "o", name: "O", type: "software", look: "" }, agents: [{ id: "manager", name: "Mia", role: "manager", title: "Manager", room: "r" }, { id: "dev", name: "Ryan", role: "developer", title: "Developer", room: "r2" }], rooms: [], decor: [], pets: [] },
});

describe("thread", () => {
  it("lists an agent's tasks oldest first, each with the request and the reply", () => {
    const t = buildThread(snap([
      { id: "b", agent: "dev", task: "second", origin: "user", status: "done", result: "did second", ts: 2 },
      { id: "a", agent: "dev", task: "first", origin: "user", status: "done", result: "did first", ts: 1 },
      { id: "x", agent: "manager", task: "other", origin: "user", status: "done", result: "no", ts: 3 },
    ]), "dev");
    expect(t.map((e) => [e.from, e.text])).toEqual([["You", "first"], ["Ryan", "did first"], ["You", "second"], ["Ryan", "did second"]]);
  });
  it("shows progress for unfinished work and the error for failed work", () => {
    const t = buildThread(snap([
      { id: "a", agent: "dev", task: "t1", origin: "user", status: "running", result: null, ts: 1 },
      { id: "b", agent: "dev", task: "t2", origin: "user", status: "error", result: "boom", ts: 2 },
    ]), "dev");
    expect(t.map((e) => e.text)).toEqual(["t1", "working…", "t2", "boom"]);
    expect(t[3].kind).toBe("error");
  });
  it("hides the engine's own wording: summary tags and the report prompt", () => {
    const t = buildThread(snap([{ id: "a", agent: "manager", task: "The founder asked: ...long internal prompt", origin: "report", status: "done", result: "<summary>\nSite is built.\n</summary>", ts: 1 }]), "manager");
    expect(t.map((e) => [e.from, e.text])).toEqual([["Office", "The team's work is back."], ["Mia", "Site is built."]]);
  });
  it("names the sender when another agent handed the task over", () => {
    expect(buildThread(snap([{ id: "a", agent: "dev", task: "build it", origin: "manager", status: "queued", result: null, ts: 1 }]), "dev")[0].from).toBe("Mia");
  });
  it("splits attached image paths off the task text", () => {
    expect(splitAttachments("look\n\n[Attached images: /a/b.png, /c/d.jpg]")).toEqual({ text: "look", images: ["/a/b.png", "/c/d.jpg"] });
    expect(splitAttachments("plain")).toEqual({ text: "plain", images: [] });
  });
});
