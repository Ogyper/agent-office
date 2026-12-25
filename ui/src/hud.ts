import type { Snapshot, Task } from "./api";

/** Tasks that wait for the user's answer, newest first. */
export function pendingAsks(s: Snapshot): Task[] {
  return Object.values(s.tasks).filter((t) => t.status === "waiting" && t.waiting_on === "user").sort((a, b) => b.ts - a.ts);
}

/** Message targets: the manager first ("auto"), then every other agent. */
export function targetOptions(s: Snapshot) {
  const others = s.layout.agents.filter((a) => a.id !== "manager").map((a) => ({ id: a.id, label: `${a.name} (${a.title})` }));
  return [{ id: "auto", label: "Manager (auto)" }, ...others];
}

export const activeTasks = (s: Snapshot) => Object.values(s.tasks).filter((t) => t.status === "running" || t.status === "queued").sort((a, b) => b.ts - a.ts);

/** New work since the last snapshot, as sender and receiver, for the note that flies across the office. */
export function newFlights(prev: Snapshot | null, next: Snapshot): { from: string; to: string }[] {
  if (!prev) return [];
  const finished = Object.values(next.tasks).find((t) => t.status === "done" && prev.tasks[t.id] && prev.tasks[t.id].status !== "done")?.agent;
  const sender = (origin: string) =>
    origin === "user" || origin === "router" ? "founder" : origin === "manager" ? "manager" : origin === "handoff" || origin === "report" ? finished : origin in next.agents || next.layout.agents.some((a) => a.id === origin) ? origin : undefined;
  return Object.values(next.tasks).filter((t) => !prev.tasks[t.id]).flatMap((t) => { const from = sender(t.origin); return from && from !== t.agent ? [{ from, to: t.agent }] : []; });
}
