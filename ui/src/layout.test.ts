import { describe, expect, it } from "vitest";
import { buildingBox, cameraFit, cellToWorld, openSlots, CELL } from "./layout";

const r = (...cells: [number, number][]) => cells.map(([col, row], i) => ({ id: `r${i}`, kind: "work", col, row }));

describe("layout", () => {
  it("open slots are only beside (right) and in front of rooms, never behind or left (same as the engine)", () => {
    expect(openSlots(r([0, 0], [1, 0]))).toEqual([[2, 0], [0, 1], [1, 1]]);
  });
  it("slots stay inside -8..8", () => {
    expect(openSlots(r([8, 8])).every(([c, rw]) => Math.abs(c) <= 8 && Math.abs(rw) <= 8)).toBe(true);
  });
  it("building box follows rooms including negative cells", () => {
    expect(buildingBox(r([0, 0], [-1, 0], [0, 1]))).toEqual({ minCol: -1, maxCol: 0, minRow: 0, maxRow: 1, cols: 2, rows: 2 });
  });
  it("cells map to world positions one CELL apart, negatives allowed", () => {
    const a = cellToWorld(0, 0), b = cellToWorld(-1, 0), c = cellToWorld(0, 1);
    expect(a.x - b.x).toBe(CELL);
    expect(c.z - a.z).toBe(CELL);
  });
  it("camera zooms out as the building grows and as the window narrows", () => {
    expect(cameraFit(4, 2, 1.6)).toBeGreaterThan(cameraFit(2, 1, 1.6));
    expect(cameraFit(2, 1, 0.5)).toBeGreaterThan(cameraFit(2, 1, 1.6));
  });
});
