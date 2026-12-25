import type { Room } from "./api";

export const CELL = 7;
export const LIMIT = 8;
type Cell = Pick<Room, "col" | "row">;

export function cellToWorld(col: number, row: number) {
  return { x: col * CELL, z: row * CELL };
}

/** Free cells beside or in front of a room (never behind its tall walls); same rule and order as the engine's open_slots. */
export function openSlots(rooms: Cell[]): [number, number][] {
  const used = new Set(rooms.map((r) => `${r.col},${r.row}`));
  const out = new Map<string, [number, number]>();
  for (const { col, row } of rooms)
    for (const [dc, dr] of [[1, 0], [0, 1]] as const) {
      const c = col + dc, rw = row + dr, k = `${c},${rw}`;
      if (!used.has(k) && Math.abs(c) <= LIMIT && Math.abs(rw) <= LIMIT) out.set(k, [c, rw]);
    }
  return [...out.values()].sort((a, b) => a[1] - b[1] || a[0] - b[0]);
}

export function buildingBox(rooms: Cell[]) {
  const cs = rooms.length ? rooms.map((r) => r.col) : [0], rs = rooms.length ? rooms.map((r) => r.row) : [0];
  const minCol = Math.min(...cs), maxCol = Math.max(...cs), minRow = Math.min(...rs), maxRow = Math.max(...rs);
  return { minCol, maxCol, minRow, maxRow, cols: maxCol - minCol + 1, rows: maxRow - minRow + 1 };
}

/** Orthographic half-height that keeps the whole building in view for a window aspect ratio. */
export function cameraFit(cols: number, rows: number, aspect: number) {
  const span = (cols + rows) * CELL * 0.5;
  return Math.max(span * 0.62, (span * 0.62 * 1.5) / aspect);
}
