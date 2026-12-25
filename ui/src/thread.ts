import type { Snapshot } from "./api";

export type Entry = { key: string; from: string; text: string; kind: "you" | "agent" | "error" | "pending"; images: string[]; ts: number };

const ATTACH = /\n*\[Attached images: ([^\]]+)\]\s*$/;
export function splitAttachments(task: string) {
  const m = ATTACH.exec(task);
  return m ? { text: task.slice(0, m.index), images: m[1].split(", ") } : { text: task, images: [] as string[] };
}

/** One agent's conversation: every task it got (who sent it) followed by its reply, oldest first. */
export function buildThread(s: Snapshot, agentId: string): Entry[] {
  const name = (id: string) => (id === "user" ? "You" : s.layout.agents.find((a) => a.id === id)?.name ?? id);
  const out: Entry[] = [];
  const tasks = Object.values(s.tasks).filter((t) => t.agent === agentId).sort((a, b) => a.ts - b.ts);
  for (const t of tasks) {
    const { text, images } = splitAttachments(t.task);
    const report = t.origin === "report"; // the engine's own prompt is not something anyone said
    out.push({ key: t.id + "q", from: report ? "Office" : name(t.origin), text: report ? "The team's work is back." : text, kind: "you", images, ts: t.ts });
    if (t.status === "done" && t.result) out.push({ key: t.id + "a", from: name(agentId), text: t.result.replace(/<\/?summary>/g, "").trim(), kind: "agent", images: [], ts: t.ts });
    else if (t.status === "error" || t.status === "blocked") out.push({ key: t.id + "a", from: name(agentId), text: t.result || "Something went wrong.", kind: "error", images: [], ts: t.ts });
    else if (t.status === "cancelled") out.push({ key: t.id + "a", from: name(agentId), text: "cancelled", kind: "pending", images: [], ts: t.ts });
    else if (t.status === "waiting") out.push({ key: t.id + "a", from: name(agentId), text: t.question ? `asked: ${t.question}` : "waiting for an answer", kind: "pending", images: [], ts: t.ts });
    else out.push({ key: t.id + "a", from: name(agentId), text: t.status === "queued" ? "waiting in line…" : "working…", kind: "pending", images: [], ts: t.ts });
  }
  return out;
}
