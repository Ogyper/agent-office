import * as THREE from "three";
import type { Snapshot } from "../api";
import { newFlights } from "../hud";
import { buildingBox, CELL, cameraFit, cellToWorld, openSlots } from "../layout";
import * as B from "./build";
import { themeFor, type Theme } from "./themes";

type Callbacks = { onHire: (cell: [number, number]) => void; onPick: (agentId: string) => void; onFloor?: (roomId: string, x: number, z: number) => void; onDecor?: (id: string) => void };
type Label = { el: HTMLElement; pos: THREE.Vector3 };
const HAIRS = ["#2e2420", "#6b4a2f", "#1f1b24", "#a8743a", "#3a2a22"];

/** Imperative three.js office. `update(snapshot)` rebuilds rooms/people only when the layout changed, and always refreshes states. */
export class OfficeScene {
  private renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  private scene = new THREE.Scene();
  private cam = new THREE.OrthographicCamera(-1, 1, 1, -1, -120, 160);
  private world = new THREE.Group();
  private labels = new THREE.Group();
  private overlay = document.createElement("div");
  private lamps: THREE.PointLight[] = [];
  private screens: THREE.Mesh[] = [];
  private hemi = new THREE.HemisphereLight(0xfff1de, 0x8aa0c0, 1.1);
  private sun = new THREE.DirectionalLight(0xfff0d8, 2.6);
  private people = new Map<string, B.Person>();
  private pets: { g: THREE.Group; home: THREE.Vector3; seed: number }[] = [];
  private tags: Label[] = [];
  private agentTags = new Map<string, HTMLElement>();
  private flights: { el: HTMLElement; from: string; to: string; start: number }[] = [];
  private layoutKey = "";
  private snap: Snapshot | null = null;
  private night = false;
  private raf = 0;
  private target = new THREE.Vector3();
  private half = 10;
  private ro: ResizeObserver;
  private floors: THREE.Mesh[] = [];
  private decorObjs = new Map<string, THREE.Object3D>();
  private ring: THREE.Mesh | null = null;
  private edit = false;
  private selected: string | null = null;
  private ray = new THREE.Raycaster();

  constructor(private host: HTMLElement, private cb: Callbacks) {
    const r = this.renderer;
    r.setPixelRatio(2); // supersample: thin isometric edges are jagged at 1x
    r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFSoftShadowMap;
    r.toneMapping = THREE.ACESFilmicToneMapping; r.toneMappingExposure = 1.05; r.outputColorSpace = THREE.SRGBColorSpace;
    r.domElement.style.cssText = "position:absolute;inset:0;display:block";
    this.overlay.style.cssText = "position:absolute;inset:0;pointer-events:none;overflow:hidden";
    host.append(r.domElement, this.overlay);
    this.scene.add(this.hemi, this.sun, this.sun.target, this.world);
    this.sun.castShadow = true; this.sun.shadow.mapSize.set(2048, 2048); this.sun.shadow.bias = -0.0004; this.sun.shadow.radius = 5;
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    let down: [number, number] | null = null;
    r.domElement.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; });
    r.domElement.addEventListener("pointerup", (e) => { if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 5) this.click(e); down = null; });
    const loop = () => { this.raf = requestAnimationFrame(loop); this.frame(performance.now() / 1000); };
    loop();
  }

  dispose() {
    cancelAnimationFrame(this.raf); this.ro.disconnect(); this.renderer.dispose();
    this.renderer.domElement.remove(); this.overlay.remove();
  }

  /** Decorate mode: clicks on the floor or on a decor item are reported to the callbacks. */
  setEdit(on: boolean, selected: string | null) {
    this.edit = on; this.selected = selected;
    this.renderer.domElement.style.cursor = on ? "crosshair" : "";
    this.ring?.parent?.remove(this.ring); this.ring = null;
    const o = selected ? this.decorObjs.get(selected) : null;
    if (o) { this.ring = new THREE.Mesh(new THREE.TorusGeometry(0.8, 0.04, 8, 32), new THREE.MeshBasicMaterial({ color: 0x7c5cff })); this.ring.rotation.x = Math.PI / 2; this.ring.position.y = 0.06; o.add(this.ring); }
  }

  private click(e: PointerEvent) {
    if (!this.edit) return;
    const b = this.renderer.domElement.getBoundingClientRect();
    this.ray.setFromCamera(new THREE.Vector2(((e.clientX - b.left) / b.width) * 2 - 1, -((e.clientY - b.top) / b.height) * 2 + 1), this.cam);
    const hits = this.ray.intersectObjects([...this.decorObjs.values(), ...this.floors], true);
    for (const h of hits) {
      let o: THREE.Object3D | null = h.object;
      while (o && !o.userData.decorId && !o.userData.roomId) o = o.parent;
      if (!o) continue;
      if (o.userData.decorId) return this.cb.onDecor?.(o.userData.decorId);
      const o2 = o.userData.origin as THREE.Vector3;
      return this.cb.onFloor?.(o.userData.roomId, Math.min(6.6, Math.max(0.4, h.point.x - o2.x + 0.5)), Math.min(6.6, Math.max(0.4, h.point.z - o2.z + 0.5)));
    }
  }

  setNight(n: boolean) {
    this.night = n;
    this.hemi.intensity = n ? 0.35 : 1.1; this.hemi.color.set(n ? 0x6677bb : 0xfff1de);
    this.sun.intensity = n ? 0.25 : 2.6; this.sun.color.set(n ? 0x8899ff : 0xfff0d8);
    this.lamps.forEach((l) => (l.intensity = n ? 28 : 0));
  }

  private resize() {
    const w = Math.max(this.host.clientWidth, 1), h = Math.max(this.host.clientHeight, 1);
    this.renderer.setSize(w, h); this.fit();
  }

  private fit() {
    const w = Math.max(this.host.clientWidth, 1), h = Math.max(this.host.clientHeight, 1), a = w / h;
    const rooms = this.snap?.layout.rooms ?? [];
    const box = buildingBox(rooms);
    const { cols, rows } = { cols: box.cols + 0.6, rows: box.rows + 0.6 };
    this.half = cameraFit(cols, rows, a);
    const c = this.cam; c.left = -this.half * a; c.right = this.half * a; c.top = this.half; c.bottom = -this.half; c.updateProjectionMatrix();
    this.target.set(((box.minCol + box.maxCol + 1) / 2) * CELL - 0.5, 0.4, ((box.minRow + box.maxRow + 1) / 2) * CELL - 0.5);
    c.position.copy(this.target).add(new THREE.Vector3(26, 26, 26)); c.lookAt(this.target);
    const s = this.sun; s.position.copy(this.target).add(new THREE.Vector3(14, 22, 8)); s.target.position.copy(this.target);
    const e = Math.max(cols, rows) * CELL + 4; Object.assign(s.shadow.camera, { left: -e, right: e, top: e, bottom: -e, near: 1, far: 90 }); s.shadow.camera.updateProjectionMatrix();
  }

  update(snap: Snapshot) {
    const news = newFlights(this.snap, snap);
    this.snap = snap;
    const key = JSON.stringify([snap.layout.rooms, snap.layout.agents.map((a) => [a.id, a.role]), snap.layout.pets, snap.layout.decor]);
    if (key !== this.layoutKey) { this.layoutKey = key; this.rebuild(); this.fit(); }
    for (const a of snap.layout.agents) {
      const st = snap.agents[a.id]?.state ?? "idle";
      const tag = this.agentTags.get(a.id);
      if (tag) { tag.querySelector("i")!.className = "dot " + (st === "working" ? "g" : st === "blocked" || st === "asking" || st === "waiting" ? "y" : ""); tag.classList.toggle("busy", st === "working"); }
    }
    news.forEach((f, i) => {
      const el = document.createElement("div"); el.className = "note"; el.textContent = "✉"; el.style.opacity = "0";
      this.overlay.append(el); this.flights.push({ el, ...f, start: performance.now() / 1000 + i * 0.35 });
    });
  }

  private clear() {
    for (const o of [...this.world.children]) {
      this.world.remove(o);
      o.traverse((c: any) => { c.geometry?.dispose?.(); const m = c.material; (Array.isArray(m) ? m : m ? [m] : []).forEach((x: any) => { x.map?.dispose?.(); x.dispose(); }); });
    }
    this.overlay.replaceChildren(); this.tags = []; this.flights = []; this.agentTags.clear(); this.people.clear(); this.pets = []; this.lamps = []; this.screens = []; this.floors = []; this.decorObjs.clear(); this.ring = null;
  }

  private tag(cls: string, html: string, pos: THREE.Vector3, click?: () => void) {
    const el = document.createElement("div"); el.className = cls; el.innerHTML = html;
    if (click) { el.style.pointerEvents = "auto"; el.style.cursor = "pointer"; el.onclick = click; }
    this.overlay.append(el); this.tags.push({ el, pos }); return el;
  }

  private rebuild() {
    this.clear();
    const snap = this.snap!; const { rooms, agents, pets } = snap.layout;
    const theme = themeFor(snap.layout.office.type);
    const byAgent = new Map(agents.map((a) => [a.id, a]));
    const occupied = new Set(rooms.map((r) => `${r.col},${r.row}`));
    for (const room of rooms) {
      const { x, z } = cellToWorld(room.col, room.row);
      const g = new THREE.Group(); g.position.set(x, 0, z); this.world.add(g);
      const themed = room.kind === "work" || room.kind === "manager" || room.kind === "founder";
      const fl = B.rbox(CELL - 0.8, 0.34, CELL - 0.8, themed ? B.floorMat(theme.floor[0], theme.floor[1], B.hash(room.id) % 20) : (B.FLOORS[room.kind] ?? B.FLOORS.empty)(), 0.02); B.put(fl, CELL / 2 - 0.5, -0.15, CELL / 2 - 0.5, g);
      fl.userData = { roomId: room.id, origin: new THREE.Vector3(x, 0, z) }; this.floors.push(fl);
      B.put(B.rbox(CELL, 0.28, CELL, B.M("#cfd5e0", 0.8), 0.02), CELL / 2 - 0.5, -0.17, CELL / 2 - 0.5, g); // corridor between rooms
      const base = B.rbox(CELL + 0.2, 0.4, CELL + 0.2, B.M("#e9e3da", 0.9), 0.05); B.put(base, CELL / 2 - 0.5, -0.5, CELL / 2 - 0.5, g);
      const inner = new THREE.Group(); inner.position.set(-0.5, 0, -0.5); g.add(inner); // room-local origin = back-left corner
      const wallMat = room.kind === "founder" ? "#efe2d0" : themed ? theme.wall : "#dfe7f1";
      if (!occupied.has(`${room.col},${room.row - 1}`)) B.put(B.rbox(CELL + 0.2, 3.2, 0.2, B.M(wallMat, 0.95), 0.03), CELL / 2, 1.6, -0.1, inner);
      if (!occupied.has(`${room.col - 1},${room.row}`)) B.put(B.rbox(0.2, 3.2, CELL + 0.2, B.M("#d6dfec", 0.95), 0.03), -0.1, 1.6, CELL / 2, inner);
      for (const d of snap.layout.decor.filter((d) => d.room === room.id)) this.addDecor(inner, d);
      this.furnish(inner, room.kind, room.agent ? byAgent.get(room.agent) ?? null : null, theme, snap.layout.office.type);
      const lp = new THREE.Vector3(x - 0.5 + CELL / 2, 0.2, z - 0.5 + CELL * 0.8);
      if (!room.agent) this.tag("rl", room.kind === "work" || room.kind === "manager" ? "empty room" : room.kind, lp);
    }
    for (const [c, r] of openSlots(rooms)) { // every free side of the building gets a "+" pad; the user picks where the next room goes
      const sw = cellToWorld(c, r); const cx = sw.x + CELL / 2 - 0.5, cz = sw.z + CELL / 2 - 0.5;
      B.put(B.rbox(3.4, 0.12, 3.4, new THREE.MeshBasicMaterial({ color: 0x8a96b5, transparent: true, opacity: 0.16 }), 0.05), cx, -0.06, cz, this.world);
      this.tag("hire", "+", new THREE.Vector3(cx, 0.5, cz), () => this.cb.onHire([c, r]));
    }
    // pets live in their home room (or the first room)
    pets.forEach((p, i) => {
      const home = rooms.find((r) => r.id === p.home) ?? rooms[0]; if (!home) return;
      const w = cellToWorld(home.col, home.row); const c = B.cat(p.coat);
      const base = new THREE.Vector3(w.x - 0.5 + 5.2, 0.05, w.z - 0.5 + 4.8 + (i % 2) * 0.6);
      c.position.copy(base); c.rotation.y = -0.8; this.world.add(c); this.pets.push({ g: c, home: base, seed: B.hash(p.id) % 100 });
      this.tag("pet", esc(p.name), new THREE.Vector3(base.x + (i ? 0.6 : -0.6), 0.9, base.z));
    });
    this.setNight(this.night); this.setEdit(this.edit, this.selected);
  }

  private addDecor(inner: THREE.Group, d: { id: string; kind: string; x: number; z: number; rot: number }) {
    const h = new THREE.Group(); h.userData.decorId = d.id;
    const mk: Record<string, () => void> = {
      plant: () => B.plant(h, 0, 0, 1), lamp: () => B.lamp(h, 0, 0, this.lamps), shelf: () => B.shelf(h, 0, 0),
      rug: () => B.rug(h, 0, 0, 2.6, 1.8, "#c9a46a"), sofa: () => B.sofa(h, 0, 0), beanbag: () => B.beanbag(h, 0, 0), table: () => B.table(h, 0, 0),
    };
    (mk[d.kind] ?? mk.plant)();
    h.position.set(d.x, 0, d.z); h.rotation.y = d.rot; inner.add(h); this.decorObjs.set(d.id, h);
  }

  private furnish(g: THREE.Group, kind: string, agent: { id: string; name: string; title: string } | null, theme: Theme, type: string) {
    const lamps = this.lamps;
    B.plant(g, 0.8, 6.0, 1.2); B.windowOn(g, 4.8, 2.1);
    if (kind === "founder") agent = { id: "founder", name: "You", title: "Founder" };
    if (kind === "manager" || kind === "work" || kind === "founder") {
      B.rug(g, 3.5, 3.2, 3.4, 2.4, kind === "manager" ? "#8aa3d9" : kind === "founder" ? "#c9a46a" : theme.rug);
      const chair = B.workstation(g, 3.5, 1.5, this.screens);
      B.lamp(g, 6.3, 1.0, lamps);
      if (type === "blank" || type === "video") B.shelf(g, 1.2, 0.5);
      if (type === "blank") B.frame(g, 2.9, 2.4, 0.9, 1.2, "#ff9a7a", "#7c5cff");
      if (kind === "work" || kind === "manager") theme.props(g, lamps);
      if (kind === "founder") { B.shelf(g, 1.2, 0.5); B.frame(g, 6.1, 2.4, 0.9, 1.2, "#7aa2ff", "#29d3c1"); }
      if (agent) {
        const h = B.hash(agent.id);
        const p = B.person({ shirt: kind === "founder" ? "#1f2a44" : theme.shirts[h % theme.shirts.length], hair: HAIRS[(h >> 3) % HAIRS.length], long: h % 3 === 0 });
        p.userData.id = agent.id; p.rotation.y = Math.PI; p.position.set(chair.position.x, 0, chair.position.z + 0.12);
        g.add(p); this.people.set(agent.id, p);
        const tp = new THREE.Vector3(); g.localToWorld(tp.set(chair.position.x, 2.35, chair.position.z + 0.12));
        const el = this.tag("tag", `<i class="dot"></i>${esc(agent.name)} · ${esc(agent.title)}`, tp, kind === "founder" ? undefined : () => this.cb.onPick(agent!.id));
        this.agentTags.set(agent.id, el);
      }
    } else if (kind === "meeting") {
      const t = B.cyl(1.7, 1.7, 0.1, B.M("#f6f1ea", 0.35), 48); t.scale.set(1, 1, 0.6); B.put(t, 3.5, 0.78, 3.4, g); B.put(B.cyl(0.2, 0.35, 0.75, B.M("#2b3042", 0.4, 0.5)), 3.5, 0.38, 3.4, g);
      [[2.2, 2.4], [4.8, 2.4], [2.2, 4.4], [4.8, 4.4]].forEach(([x, z]) => B.put(B.rbox(0.7, 0.14, 0.7, B.M("#3b4466", 0.85), 0.07), x, 0.5, z, g));
    } else if (kind === "lounge") {
      B.put(B.rbox(3.2, 0.5, 1.2, B.M("#9b7bd0", 0.9), 0.15), 3.2, 0.3, 4.6, g); B.put(B.rbox(3.2, 0.8, 0.3, B.M("#9b7bd0", 0.9), 0.12), 3.2, 0.75, 5.1, g);
      B.rug(g, 3.2, 3.2, 3.6, 2.2, "#f2c9a0");
    }
  }

  private screenPos(v: THREE.Vector3) {
    v.project(this.cam);
    return [(v.x * 0.5 + 0.5) * this.host.clientWidth, (-v.y * 0.5 + 0.5) * this.host.clientHeight];
  }

  /** A sent note arcs from the sender's head to the receiver's. */
  private fly(t: number) {
    this.flights = this.flights.filter((f) => {
      const k = (t - f.start) / 1.6, a = this.people.get(f.from), b = this.people.get(f.to);
      if (k >= 1 || !a || !b) { f.el.remove(); return false; }
      if (k < 0) return true;
      const e = k * k * (3 - 2 * k), v = a.getWorldPosition(new THREE.Vector3()).lerp(b.getWorldPosition(new THREE.Vector3()), e);
      v.y += 2.2 + Math.sin(e * Math.PI) * 2.6;
      const [x, y] = this.screenPos(v);
      f.el.style.opacity = "1";
      f.el.style.transform = `translate(${x}px,${y}px) translate(-50%,-50%) rotate(${Math.sin(k * 9) * 10}deg)`;
      return true;
    });
  }

  private frame(t: number) {
    const snap = this.snap;
    this.people.forEach((p, id) => {
      const working = snap?.agents[id]?.state === "working";
      p.userData.arms.forEach((a, i) => { a.rotation.x = working ? Math.sin(t * 14 + i * 2) * 0.12 : 0; });
      p.userData.head.rotation.y = working ? Math.sin(t * 1.3) * 0.06 : Math.sin(t * 0.5 + id.length) * 0.2;
      p.userData.torso.rotation.x = 0.06;
    });
    this.screens.forEach((s, i) => ((s.material as THREE.MeshStandardMaterial).emissiveIntensity = 0.8 + Math.sin(t * 2 + i) * 0.08));
    this.pets.forEach((p) => { p.g.position.y = p.home.y + Math.sin(t * 1.5 + p.seed) * 0.01; p.g.rotation.z = Math.sin(t * 0.8 + p.seed) * 0.02; });
    this.renderer.render(this.scene, this.cam);
    for (const { el, pos } of this.tags) {
      const [x, y] = this.screenPos(pos.clone());
      el.style.transform = `translate(${x}px,${y}px) translate(-50%,-100%)`;
    }
    this.fly(t);
  }
}

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
