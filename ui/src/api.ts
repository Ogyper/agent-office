export type Agent = { state: string; activity: string; walking_to: string | null; name: string; role: string; room: string; model: string; effort: string; tokens: { written: number; cached: number } };
export type Task = { id: string; agent: string; task: string; origin: string; status: string; waiting_on: string | null; question?: string; asked?: string; result: string | null; ts: number };
export type LayoutAgent = { id: string; name: string; role: string; title: string; room: string };
export type Room = { id: string; kind: string; col: number; row: number; agent?: string | null };
export type Pet = { id: string; coat: string; name: string; home: string };
export type Decor = { id: string; kind: string; room: string; x: number; z: number; rot: number };
export type Layout = { office: { id: string; name: string; type: string; look: string }; agents: LayoutAgent[]; rooms: Room[]; decor: Decor[]; pets: Pet[] };
export type Snapshot = { agents: Record<string, Agent>; tasks: Record<string, Task>; layout: Layout };
export type OfficeInfo = { id: string; name: string; type: string; agents: number };
export type PackInfo = { id: string; title: string; description: string; roles: { id: string; title: string }[] };

export class ApiError extends Error {
  constructor(message: string, public status = 0) { super(message); }
}

export const MAX_TASK = 4000;
export function validateTask(text: string): string | null {
  if (!text.trim()) return "Write a message first.";
  if (text.length > MAX_TASK) return `Message is too long (max ${MAX_TASK} characters).`;
  return null;
}

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError("Cannot reach the office server. Is `python start.py` still running?");
  }
  let data: any = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) throw new ApiError(data?.error ?? `Server error (${res.status})`, res.status);
  return data as T;
}

const q = (id: string) => encodeURIComponent(id);
export const listOffices = () => call<OfficeInfo[]>("GET", "/api/offices");
export const getPacks = () => call<PackInfo[]>("GET", "/api/packs");
export const getState = (id: string) => call<Snapshot>("GET", `/api/state?office=${q(id)}`);
export const createOffice = (name: string, pack: string, project_folder: string) => call<{ id: string }>("POST", "/api/offices", { name, pack, project_folder });
export const postTask = async (office: string, agent: string, text: string) => {
  const bad = validateTask(text);
  if (bad) throw new ApiError(bad.replace("Write a message first.", "Message is empty."));
  return call<{ task_ids: string[] }>("POST", "/api/task", { office, agent, task: text.trim() });
};
export const postAnswer = (office: string, task_id: string, text: string) => call<{ ok: true }>("POST", "/api/answer", { office, task_id, text });
export const postCancel = (office: string, task_id: string) => call<{ ok: true }>("POST", "/api/cancel", { office, task_id });
export const postHire = (office: string, role: string, cell?: [number, number]) =>
  call<{ agent: LayoutAgent }>("POST", "/api/hire", { office, role, ...(cell ? { col: cell[0], row: cell[1] } : {}) });

/** Uploads one image to the office's project inbox; returns the path agents can read. */
export async function uploadImage(office: string, file: File): Promise<string> {
  if (!/^image\/(png|jpeg|gif|webp)$/.test(file.type)) throw new ApiError("Only PNG, JPEG, GIF or WebP images.");
  if (file.size > 8 * 1024 * 1024) throw new ApiError("Image is too big (max 8 MB).");
  let res: Response;
  try {
    res = await fetch(`/api/upload?office=${encodeURIComponent(office)}`, { method: "POST", headers: { "X-Filename": encodeURIComponent(file.name) }, body: file });
  } catch { throw new ApiError("Cannot reach the office server. Is `python start.py` still running?"); }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(data?.error ?? `Upload failed (${res.status})`, res.status);
  return data.path as string;
}
export const postFire = (office: string, agent: string) => call<{ ok: true }>("POST", "/api/fire", { office, agent });
export const postLayout = (office: string, rooms: Room[], decor: Decor[]) => call<{ ok: true }>("POST", "/api/layout", { office, rooms, decor });

export function openEvents(office: string, onEvent: () => void): () => void {
  const es = new EventSource(`/api/events?office=${q(office)}`);
  es.onmessage = () => onEvent();
  return () => es.close();
}
