import * as THREE from "three";
import * as B from "./build";

export type Theme = { floor: ["wood" | "carpet" | "plain", string]; wall: string; rug: string; shirts: string[]; props: (g: THREE.Object3D, lights: THREE.PointLight[]) => void };

const rack = (g: THREE.Object3D, x: number, z: number) => {
  B.put(B.rbox(0.9, 2.0, 0.7, B.M("#1c2030", 0.4, 0.4), 0.04), x, 1.0, z, g);
  for (let i = 0; i < 7; i++) B.put(B.rbox(0.6, 0.05, 0.05, B.M(i % 3 ? "#29d3c1" : "#7aa2ff", 0.3, 0, { emissive: i % 3 ? "#29d3c1" : "#7aa2ff", emissiveIntensity: 0.9 }), 0.01), x, 0.3 + i * 0.25, z + 0.36, g);
};
const board = (g: THREE.Object3D, x: number) => {
  B.put(B.rbox(2.2, 1.3, 0.08, B.M("#f6f1ea", 0.6), 0.02), x, 2.0, 0.06, g);
  ["#ffc857", "#ff8fb3", "#7aa2ff", "#29d3c1", "#c4b5ff"].forEach((c, i) => B.put(B.rbox(0.3, 0.3, 0.02, B.M(c, 0.7), 0.01), x - 0.8 + (i % 3) * 0.7, 2.25 - Math.floor(i / 3) * 0.55, 0.12, g));
};
const softbox = (g: THREE.Object3D, x: number, z: number, lights: THREE.PointLight[]) => {
  B.put(B.cyl(0.04, 0.04, 2.0, B.M("#2b3042", 0.4, 0.6)), x, 1.0, z, g);
  B.put(B.rbox(1.0, 1.2, 0.12, B.M("#ffffff", 0.4, 0, { emissive: "#fff6e0", emissiveIntensity: 0.55 }), 0.03), x, 2.1, z, g);
  void lights;
};
const tripod = (g: THREE.Object3D, x: number, z: number) => {
  [-0.3, 0, 0.3].forEach((a) => { const l = B.cyl(0.02, 0.02, 1.3, B.M("#2b3042", 0.4, 0.6)); B.put(l, x + Math.sin(a * 3) * 0.3, 0.6, z + Math.cos(a * 3) * 0.1, g); l.rotation.z = a; });
  B.put(B.rbox(0.5, 0.3, 0.3, B.M("#1c2030", 0.4, 0.5), 0.04), x, 1.45, z, g); B.put(B.cyl(0.1, 0.1, 0.25, B.M("#111", 0.3), 16), x, 1.45, z + 0.28, g).rotation.x = Math.PI / 2;
};
const easel = (g: THREE.Object3D, x: number, z: number) => {
  [-0.4, 0.4].forEach((a) => { const l = B.rbox(0.06, 1.8, 0.06, B.M("#a9794a", 0.6), 0.01); B.put(l, x + a, 0.9, z, g); l.rotation.z = -a * 0.2; });
  B.put(B.rbox(1.0, 0.8, 0.05, B.M("#fff", 0.6), 0.01), x, 1.3, z + 0.05, g);
  ["#ff8fb3", "#7c5cff", "#ffc857"].forEach((c, i) => B.put(B.sph(0.14, B.M(c, 0.7), 1.4, 0.6, 0.3), x - 0.25 + i * 0.25, 1.3 + (i % 2) * 0.15, z + 0.1, g));
};
const swatches = (g: THREE.Object3D, x: number) =>
  ["#ff8fb3", "#ffc857", "#29d3c1", "#7aa2ff", "#c4b5ff", "#ff7a59"].forEach((c, i) => B.put(B.rbox(0.35, 0.5, 0.04, B.M(c, 0.6), 0.01), x + i * 0.42, 2.1, 0.07, g));
const globe = (g: THREE.Object3D, x: number, z: number) => {
  B.put(B.cyl(0.18, 0.22, 0.9, B.M("#2b3042", 0.4, 0.5)), x, 0.45, z, g); B.put(B.sph(0.4, B.M("#4f7fd0", 0.5)), x, 1.25, z, g);
  B.put(B.sph(0.2, B.M("#4f9d68", 0.7), 1, 0.8, 1), x + 0.18, 1.35, z + 0.22, g);
};
const whiteboard = (g: THREE.Object3D, x: number) => {
  B.put(B.rbox(2.4, 1.4, 0.08, B.M("#fdfdfd", 0.4), 0.02), x, 2.0, 0.06, g);
  for (let i = 0; i < 4; i++) B.put(B.rbox(1.6 - i * 0.2, 0.04, 0.02, B.M(["#7aa2ff", "#ff8fb3", "#29d3c1", "#ffc857"][i], 0.5), 0.005), x - 0.3 + i * 0.05, 2.4 - i * 0.28, 0.12, g);
};

export const THEMES: Record<string, Theme> = {
  software: { floor: ["wood", "#c79a63"], wall: "#dfe7f1", rug: "#d9856b", shirts: ["#7c5cff", "#29d3c1", "#7aa2ff", "#c4b5ff"], props: (g) => { rack(g, 6.2, 4.4); board(g, 1.4); } },
  video: { floor: ["carpet", "#2f3447"], wall: "#454b66", rug: "#7c5cff", shirts: ["#ff7a59", "#ff8fb3", "#ffc857", "#29d3c1"], props: (g, l) => { softbox(g, 6.0, 4.0, l); tripod(g, 1.4, 4.2); } },
  "design-marketing": { floor: ["wood", "#e9d9c3"], wall: "#fbe3ec", rug: "#ffc857", shirts: ["#ff8fb3", "#ffc857", "#c4b5ff", "#29d3c1"], props: (g) => { easel(g, 6.0, 4.0); swatches(g, 0.7); } },
  research: { floor: ["wood", "#8a6b4a"], wall: "#e8e2d2", rug: "#4f7f6e", shirts: ["#4f9d68", "#7aa2ff", "#a8743a", "#c4b5ff"], props: (g) => { globe(g, 6.0, 4.2); whiteboard(g, 1.6); B.shelf(g, 6.1, 0.5); } },
  blank: { floor: ["wood", "#c79a63"], wall: "#dfe7f1", rug: "#d9856b", shirts: ["#7c5cff", "#29d3c1", "#ff8fb3", "#ffc857", "#7aa2ff"], props: () => {} },
};
export const themeFor = (type: string): Theme => THEMES[type] ?? THEMES.blank;
