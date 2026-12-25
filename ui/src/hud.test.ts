import { describe, expect, it } from "vitest";
import { newFlights, pendingAsks, targetOptions } from "./hud";
import type { Snapshot } from "./api";

const snap = (tasks: any, agents: any = {}): Snapshot => ({ agents, tasks, layout: { office: { id: "o", name: "O", type: "t", look: "" }, agents: [{ id: "manager", name: "Michael", role: "manager", title: "Manager", room: "r0" }, { id: "dev", name: "Ryan", role: "developer", title: "Developer", room: "r1" }], rooms: [], decor: [], pets: [] } });

describe("hud helpers", () => {
  it("lists only tasks waiting on the user, newest first", () => {
    const s = snap({ a: { id: "a", status: "waiting", waiting_on: "user", question: "Which db?", agent: "manager", ts: 1 }, b: { id: "b", status: "waiting", waiting_on: "dev", agent: "x", ts: 3 }, c: { id: "c", status: "waiting", waiting_on: "user", question: "Color?", agent: "manager", ts: 2 }, d: { id: "d", status: "done", waiting_on: null, agent: "dev", ts: 4 } });
    expect(pendingAsks(s).map((t) => t.id)).toEqual(["c", "a"]);
  });
  it("message targets: manager first (auto), then the others", () => {
    const o = targetOptions(snap({}));
    expect(o[0]).toEqual({ id: "auto", label: "Manager (auto)" });
    expect(o.map((x) => x.id)).toEqual(["auto", "dev"]);
  });
  it("shows who passed each new piece of work to whom", () => {
    const t = (id: string, agent: string, origin: string, status = "queued") => ({ id, agent, origin, status, waiting_on: null, ts: 1 });
    const before = snap({ a: t("a", "designer", "manager", "running") });
    const after = snap({ a: t("a", "designer", "manager", "done"), b: t("b", "dev", "handoff"), c: t("c", "manager", "report"), d: t("d", "dev", "manager"), e: t("e", "manager", "user") });
    expect(newFlights(before, after)).toEqual([{ from: "designer", to: "dev" }, { from: "designer", to: "manager" }, { from: "manager", to: "dev" }, { from: "founder", to: "manager" }]);
    expect(newFlights(null, after)).toEqual([]);
  });
});
