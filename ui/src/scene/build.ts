import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";

export const M = (c: string | number, r = 0.7, m = 0, extra: object = {}) => new THREE.MeshStandardMaterial({ color: c, roughness: r, metalness: m, ...extra });
const sh = <T extends THREE.Object3D>(o: T): T => { o.castShadow = o.receiveShadow = true; return o; };
export function rbox(w: number, h: number, d: number, mat: THREE.Material, r = 0.04) {
  return sh(new THREE.Mesh(new RoundedBoxGeometry(w, h, d, 3, Math.min(r, w / 2 - 0.001, h / 2 - 0.001, d / 2 - 0.001)), mat));
}
export const cyl = (rt: number, rb: number, h: number, mat: THREE.Material, seg = 24) => sh(new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, h, seg), mat));
export const sph = (r: number, mat: THREE.Material, sx = 1, sy = 1, sz = 1) => { const m = sh(new THREE.Mesh(new THREE.SphereGeometry(r, 24, 16), mat)); m.scale.set(sx, sy, sz); return m; };
export const cap = (r: number, l: number, mat: THREE.Material) => sh(new THREE.Mesh(new THREE.CapsuleGeometry(r, l, 6, 12), mat));
export function put<T extends THREE.Object3D>(o: T, x: number, y: number, z: number, parent: THREE.Object3D): T { o.position.set(x, y, z); parent.add(o); return o; }

function rnd(seed: number) { let s = seed; return () => (s = (s * 16807) % 2147483647) / 2147483647; }
function canvasTex(w: number, h: number, draw: (g: CanvasRenderingContext2D, w: number, h: number) => void, rep: [number, number] = [1, 1]) {
  const c = document.createElement("canvas"); c.width = w; c.height = h; draw(c.getContext("2d")!, w, h);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(rep[0], rep[1]); t.anisotropy = 4; return t;
}
const woodTex = (base: string, seed: number, rep: [number, number]) => canvasTex(512, 512, (g, w, h) => {
  const r = rnd(seed); g.fillStyle = base; g.fillRect(0, 0, w, h);
  for (let y = 0; y < h; y += 64) {
    g.fillStyle = `rgba(${r() > 0.5 ? "255,235,200" : "60,35,15"},${0.04 + r() * 0.1})`; g.fillRect(0, y, w, 64);
    g.fillStyle = "rgba(40,25,10,.35)"; g.fillRect(0, y, w, 2);
    for (let k = 0; k < 30; k++) { g.strokeStyle = `rgba(60,38,18,${0.05 + r() * 0.08})`; g.beginPath(); const yy = y + 4 + r() * 56; g.moveTo(r() * w, yy); g.lineTo(r() * w, yy + (r() - 0.5) * 3); g.stroke(); }
  }
}, rep);
const carpetTex = (base: string, rep: [number, number]) => canvasTex(256, 256, (g, w, h) => {
  g.fillStyle = base; g.fillRect(0, 0, w, h); const r = rnd(7);
  for (let i = 0; i < 5000; i++) { g.fillStyle = `rgba(255,255,255,${r() * 0.05})`; g.fillRect(r() * w, r() * h, 2, 2); }
}, rep);

export const floorMat = (kind: "wood" | "carpet" | "plain", color: string, seed = 3): THREE.Material =>
  kind === "wood" ? new THREE.MeshStandardMaterial({ map: woodTex(color, seed, [2.4, 2.4]), roughness: 0.55 })
  : kind === "carpet" ? new THREE.MeshStandardMaterial({ map: carpetTex(color, [3, 3]), roughness: 0.95 }) : M(color, 0.5);

export const FLOORS: Record<string, () => THREE.Material> = {
  manager: () => new THREE.MeshStandardMaterial({ map: woodTex("#b98a55", 3, [2.4, 2.4]), roughness: 0.55 }),
  work: () => new THREE.MeshStandardMaterial({ map: woodTex("#c79a63", 11, [2.4, 2.4]), roughness: 0.55 }),
  meeting: () => new THREE.MeshStandardMaterial({ map: carpetTex("#5c6f9c", [3, 3]), roughness: 0.95 }),
  lounge: () => new THREE.MeshStandardMaterial({ map: carpetTex("#8d6e9f", [3, 3]), roughness: 0.95 }),
  kitchen: () => M("#e9e3da", 0.4), restroom: () => M("#cfe3ea", 0.3), game: () => M("#3b4f6b", 0.7), empty: () => M("#e6e0d6", 0.9),
};

// ---------- furniture (local room coordinates: x 0..7 right, z 0..7 toward the viewer; back wall at z=0)
export function plant(g: THREE.Object3D, x: number, z: number, s = 1) {
  const p = new THREE.Group(); put(cyl(0.32 * s, 0.24 * s, 0.5 * s, M("#f1ece4", 0.6)), 0, 0.25 * s, 0, p);
  const lm = M("#4f9d68", 0.7);
  ([[0, 0.95, 0, 0.46], [-0.2, 0.75, 0.1, 0.34], [0.22, 0.8, -0.05, 0.36]] as const).forEach(([a, b, c, r]) => put(sph(r * s, lm), a * s, b * s, c * s, p));
  return put(p, x, 0, z, g);
}
export function lamp(g: THREE.Object3D, x: number, z: number, lights: THREE.PointLight[]) {
  const l = new THREE.Group(); put(cyl(0.18, 0.22, 0.05, M("#2b3042", 0.5, 0.5)), 0, 0.03, 0, l); put(cyl(0.025, 0.025, 1.5, M("#2b3042", 0.5, 0.5)), 0, 0.8, 0, l);
  put(cyl(0.22, 0.32, 0.3, new THREE.MeshStandardMaterial({ color: "#fff3df", emissive: "#ffcf8a", emissiveIntensity: 0.05, roughness: 0.8 }), 20), 0, 1.58, 0, l);
  put(l, x, 0, z, g);
  const pl = new THREE.PointLight(0xffc27a, 0, 8, 1.6); pl.position.set(x, 1.55, z); g.add(pl); lights.push(pl);
}
export function shelf(g: THREE.Object3D, x: number, z: number) {
  const s = new THREE.Group(); put(rbox(1.9, 2.4, 0.5, M("#cfa97a", 0.6), 0.03), 0, 1.2, 0, s);
  [0.45, 1.0, 1.55, 2.1].forEach((y, i) => {
    put(rbox(1.7, 0.05, 0.46, M("#a9794a", 0.6)), 0, y, 0.02, s); const r = rnd(i + 3); let bx = -0.8;
    while (bx < 0.7) { const w = 0.08 + r() * 0.1, h = 0.3 + r() * 0.25; put(rbox(w, h, 0.3, M(["#7c5cff", "#29d3c1", "#ff8fb3", "#ffc857", "#7aa2ff"][Math.floor(r() * 5)], 0.6), 0.01), bx + w / 2, y + 0.03 + h / 2, 0.02, s); bx += w + 0.02; }
  });
  put(s, x, 0, z, g);
}
export function sofa(g: THREE.Object3D, x: number, z: number) {
  const s = new THREE.Group(); const m = M("#9b7bd0", 0.9);
  put(rbox(2.2, 0.5, 0.9, m, 0.15), 0, 0.3, 0, s); put(rbox(2.2, 0.75, 0.25, m, 0.1), 0, 0.7, 0.4, s);
  [-1, 1].forEach((k) => put(rbox(0.25, 0.65, 0.9, m, 0.1), k * 1.05, 0.45, 0, s)); return put(s, x, 0, z, g);
}
export function beanbag(g: THREE.Object3D, x: number, z: number) {
  const s = new THREE.Group(); put(sph(0.5, M("#ff8fb3", 0.95), 1, 0.7, 1), 0, 0.3, 0, s); put(sph(0.28, M("#ff8fb3", 0.95), 1, 0.7, 1), 0, 0.62, 0.1, s); return put(s, x, 0, z, g);
}
export function table(g: THREE.Object3D, x: number, z: number) {
  const s = new THREE.Group(); put(cyl(0.6, 0.6, 0.07, M("#f6f1ea", 0.4), 32), 0, 0.5, 0, s); put(cyl(0.07, 0.1, 0.5, M("#2b3042", 0.4, 0.5)), 0, 0.25, 0, s);
  put(cyl(0.07, 0.07, 0.16, M("#ff7a59", 0.5)), 0.15, 0.62, 0, s); return put(s, x, 0, z, g);
}
export function frame(g: THREE.Object3D, x: number, y: number, w: number, h: number, c1: string, c2: string) {
  put(rbox(w, h, 0.06, M("#2b3042", 0.5)), x, y, 0.05, g);
  const t = canvasTex(64, 64, (c, W, H) => { const gr = c.createLinearGradient(0, 0, W, H); gr.addColorStop(0, c1); gr.addColorStop(1, c2); c.fillStyle = gr; c.fillRect(0, 0, W, H); });
  put(new THREE.Mesh(new THREE.PlaneGeometry(w - 0.14, h - 0.14), new THREE.MeshStandardMaterial({ map: t, roughness: 0.6 })), x, y, 0.09, g);
}
export function rug(g: THREE.Object3D, x: number, z: number, w: number, d: number, c: string) { put(rbox(w, 0.03, d, M(c, 0.95), 0.01), x, 0.02, z, g); }
export function windowOn(g: THREE.Object3D, x: number, y: number) {
  const sky = canvasTex(64, 128, (c, W, H) => { const gr = c.createLinearGradient(0, 0, 0, H); gr.addColorStop(0, "#79b8ff"); gr.addColorStop(1, "#e8f4ff"); c.fillStyle = gr; c.fillRect(0, 0, W, H); });
  put(new THREE.Mesh(new THREE.PlaneGeometry(2.6, 1.7), new THREE.MeshBasicMaterial({ map: sky })), x, y, 0.02, g);
  [[0, 0.9, 2.8, 0.12], [0, -0.9, 2.8, 0.12], [-1.4, 0, 0.12, 1.9], [1.4, 0, 0.12, 1.9], [0, 0, 0.08, 1.8]].forEach(([a, b, w, h]) => put(rbox(w, h, 0.12, M("#fff", 0.5)), x + a, y + b, 0.07, g));
}

/** A desk with monitor and chair; returns the chair so the person can sit on it. */
export function workstation(g: THREE.Object3D, x: number, z: number, screens: THREE.Mesh[]) {
  const d = new THREE.Group(); put(rbox(3.2, 0.09, 1.4, M("#e8ddcf", 0.5), 0.03), 0, 0.78, 0, d);
  [[-1.45, -0.55], [1.45, -0.55], [-1.45, 0.55], [1.45, 0.55]].forEach(([a, b]) => put(cyl(0.05, 0.05, 0.78, M("#2b3042", 0.4, 0.6)), a, 0.39, b, d));
  put(rbox(0.5, 0.04, 0.3, M("#2b3042", 0.4, 0.5)), 0, 0.85, -0.3, d); put(cyl(0.04, 0.05, 0.35, M("#2b3042", 0.4, 0.5)), 0, 1.02, -0.3, d);
  put(rbox(1.6, 0.95, 0.06, M("#1c2030", 0.4, 0.3)), 0, 1.58, -0.3, d);
  const tex = canvasTex(512, 300, (c, w, h) => {
    c.fillStyle = "#0f1424"; c.fillRect(0, 0, w, h); const r = rnd(5); const cols = ["#7aa2ff", "#29d3c1", "#ff8fb3", "#ffc857", "#c4b5ff"];
    for (let y = 24, i = 0; y < h - 10; y += 22, i++) { let px = 24 + (i % 3) * 22; for (let k = 0; k < 4; k++) { const len = 30 + r() * 90; c.fillStyle = cols[(i + k) % 5]; c.fillRect(px, y, len, 9); px += len + 10; } }
  });
  const scr = put(new THREE.Mesh(new THREE.PlaneGeometry(1.5, 0.85), new THREE.MeshStandardMaterial({ map: tex, emissiveMap: tex, emissive: 0xffffff, emissiveIntensity: 0.9, roughness: 0.3 })), 0, 1.58, -0.26, d);
  screens.push(scr);
  put(rbox(0.9, 0.03, 0.3, M("#f5f5f7", 0.5)), 0, 0.85, 0.3, d); put(cyl(0.09, 0.08, 0.14, M("#ff7a59", 0.5)), 1.2, 0.87, 0.1, d);
  put(d, x, 0, z, g);
  const c = new THREE.Group(); put(cyl(0.04, 0.04, 0.45, M("#2b3042", 0.4, 0.6)), 0, 0.3, 0, c); put(cyl(0.32, 0.32, 0.04, M("#2b3042", 0.4, 0.6), 5), 0, 0.06, 0, c);
  put(rbox(0.75, 0.14, 0.7, M("#3b4466", 0.85), 0.07), 0, 0.55, 0, c); put(rbox(0.7, 0.8, 0.12, M("#3b4466", 0.85), 0.06), 0, 0.98, 0.34, c);
  return put(c, x, 0, z + 1.1, g);
}

// ---------- people. Origin at the feet when standing; when seated, put the origin at chair (x, y .1, z + .22) facing the desk.
export type Person = THREE.Group & { userData: { head: THREE.Object3D; torso: THREE.Object3D; arms: THREE.Group[]; id: string } };
export function person(opts: { shirt: string; hair: string; skin?: string; long?: boolean }): Person {
  const g = new THREE.Group() as Person; const sm = M(opts.skin ?? "#f0c3a0", 0.6), shm = M(opts.shirt, 0.8), hm = M(opts.hair, 0.7), pm = M("#2d3550", 0.8);
  const torso = put(cap(0.23, 0.34, shm), 0, 0.98, 0, g); const head = new THREE.Group(); put(head, 0, 1.58, 0, g);
  put(sph(0.2, sm), 0, 0, 0, head); put(sph(0.215, hm, 1, 0.78, 1.02), 0, 0.07, -0.02, head); if (opts.long) put(sph(0.2, hm, 1.05, 1.4, 0.7), 0, -0.12, -0.1, head);
  put(sph(0.022, M("#1a1a22", 0.3)), -0.07, -0.02, 0.18, head); put(sph(0.022, M("#1a1a22", 0.3)), 0.07, -0.02, 0.18, head);
  const arms: THREE.Group[] = [];
  [-1, 1].forEach((s) => {
    const a = new THREE.Group(); put(a, s * 0.3, 1.14, 0, g);
    const up = put(cap(0.07, 0.26, shm), 0, -0.17, 0.05, a); up.rotation.x = -0.9; put(sph(0.07, sm), 0, -0.3, 0.28, a); arms.push(a);
  });
  [-1, 1].forEach((s) => {
    put(cap(0.1, 0.3, pm), s * 0.14, 0.62, 0.22, g).rotation.x = Math.PI / 2; put(cap(0.085, 0.3, pm), s * 0.14, 0.3, 0.45, g);
    put(rbox(0.16, 0.08, 0.26, M("#f4f4f4", 0.6)), s * 0.14, 0.1, 0.5, g);
  });
  g.userData = { head, torso, arms, id: "" };
  return g;
}

// ---------- pets
export function cat(coat: string): THREE.Group {
  const white = coat === "white-tabby"; const fur = M(white ? "#f5f2ee" : "#8a8f99", 0.9); const g = new THREE.Group();
  const body = put(sph(0.3, fur, 1.35, 0.8, 0.95), 0, 0.22, 0, g); const head = put(sph(0.19, fur), 0.36, 0.3, 0, g);
  [-1, 1].forEach((s) => { const e = put(sh(new THREE.Mesh(new THREE.ConeGeometry(0.06, 0.12, 4), fur)), 0.38, 0.48, s * 0.11, g); e.rotation.x = s * 0.15; });
  put(cap(0.05, 0.4, fur), -0.38, 0.18, 0.12, g).rotation.z = 1.2;
  if (white) { // tabby: small black spots on back, flanks, head and tail
    const dark = M("#1b1b1f", 0.9); const r = rnd(42);
    for (let i = 0; i < 11; i++) put(sph(0.035 + r() * 0.025, dark, 1.2, 0.5, 1.2), -0.3 + r() * 0.5, 0.3 + r() * 0.07, (r() - 0.5) * 0.45, g);
    for (let i = 0; i < 3; i++) put(sph(0.028, dark, 1, 0.5, 1), 0.34 + r() * 0.08, 0.46, (r() - 0.5) * 0.18, g);
    put(sph(0.03, dark, 1, 1, 1), -0.5, 0.22, 0.2, g);
  }
  [-1, 1].forEach((s) => put(sph(0.022, M("#1a1a22", 0.3)), 0.52, 0.33, s * 0.07, g));
  g.userData.body = body; g.userData.head = head;
  return g;
}
export const hash = (s: string) => { let h = 7; for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; };
