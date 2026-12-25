import { useEffect, useRef, useState } from "react";
import "./styles.css";
import { getPacks, postAnswer, postCancel, postFire, postHire, postLayout, postTask, createOffice, uploadImage, validateTask, type Decor, type PackInfo, type Snapshot } from "./api";
import { useOffice, useOffices } from "./store";
import { OfficeScene } from "./scene/OfficeScene";
import { activeTasks, pendingAsks, targetOptions } from "./hud";
import { buildThread } from "./thread";

type Dlg = { kind: "hire"; cell: [number, number] } | { kind: "new" } | null;

export function App() {
  const { offices, error: listErr, refresh: refreshList } = useOffices();
  const [officeId, setOfficeId] = useState<string | null>(null);
  const { snap, error, refresh } = useOffice(officeId);
  const [night, setNight] = useState(false);
  const [editing, setEditing] = useState(false);
  const [dlg, setDlg] = useState<Dlg>(null);
  const [selected, setSelected] = useState("manager");
  const [toast, setToast] = useState<string | null>(null);
  const say = (e: unknown) => { setToast((e as Error).message); window.setTimeout(() => setToast(null), 5000); };
  useEffect(() => { document.body.classList.toggle("night", night); }, [night]);
  useEffect(() => { if (offices && offices.length && !offices.some((o) => o.id === officeId)) setOfficeId(offices[0].id); }, [offices, officeId]);
  useEffect(() => { if (snap && !snap.layout.agents.some((a) => a.id === selected)) setSelected("manager"); }, [snap, selected]);
  const guard = (fn: () => Promise<unknown>) => async () => { try { await fn(); await refresh(); } catch (e) { say(e); } };

  return (
    <>
      <div className="bar">
        <button className="btn primary" onClick={() => setDlg({ kind: "new" })}>＋ New office</button>
        {offices && offices.length > 1 ? (
          <select value={officeId ?? ""} onChange={(e) => setOfficeId(e.target.value)}>{offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select>
        ) : <span className="name">{snap?.layout.office.name}</span>}
        <span className="sp" />
        {snap && <button className={"btn" + (editing ? " primary" : "")} onClick={() => setEditing(!editing)}>{editing ? "✓ Done" : "🎨 Decorate"}</button>}
        <button className="btn" onClick={() => setNight(!night)}>{night ? "☀ Day" : "☾ Night"}</button>
      </div>
      {(listErr || error) && <div className="toast">{listErr || error}</div>}
      {toast && <div className="toast">{toast}</div>}
      {offices && offices.length === 0 && (
        <div className="empty"><h2>Welcome to Agent Office</h2><p>Create your first office. You are the founder; a manager is hired for you.</p><button className="btn primary" onClick={() => setDlg({ kind: "new" })}>＋ New office</button></div>
      )}
      {snap && officeId && <Office key={officeId} id={officeId} snap={snap} night={night} editing={editing} onHire={(cell) => setDlg({ kind: "hire", cell })} guard={guard} say={say} selected={selected} setSelected={setSelected} />}
      {dlg?.kind === "hire" && snap && officeId && <HireDialog officeType={snap.layout.office.type} onClose={() => setDlg(null)}
        onHire={async (role) => { try { await postHire(officeId, role, dlg.cell); await refresh(); await refreshList(); setDlg(null); } catch (e) { say(e); setDlg(null); } }} />}
      {dlg?.kind === "new" && <NewOfficeDialog onClose={() => setDlg(null)} onCreate={async (n, p, f) => { try { const r = await createOffice(n, p, f); await refreshList(); setOfficeId(r.id); setSelected("manager"); setDlg(null); } catch (e) { say(e); } }} />}
    </>
  );
}

const DECOR: [string, string][] = [["plant", "🪴 Plant"], ["lamp", "💡 Lamp"], ["shelf", "📚 Shelf"], ["rug", "🟫 Rug"], ["sofa", "🛋 Sofa"], ["beanbag", "🫘 Beanbag"], ["table", "☕ Table"]];

type Chip = { name: string; path: string; url: string };

function Office(props: { id: string; snap: Snapshot; night: boolean; editing: boolean; onHire: (cell: [number, number]) => void; guard: (f: () => Promise<unknown>) => () => void; say: (e: unknown) => void; selected: string; setSelected: (s: string) => void }) {
  const { id, snap, night, selected, setSelected } = props;
  const host = useRef<HTMLDivElement>(null);
  const scene = useRef<OfficeScene | null>(null);
  const cbs = useRef<typeof props & { floorClick?: (r: string, x: number, z: number) => void; decorClick?: (d: string) => void }>(props); cbs.current = { ...props, floorClick: undefined, decorClick: undefined };
  const [armed, setArmed] = useState<string | null>(null);
  const [selDecor, setSelDecor] = useState<string | null>(null);
  const saveDecor = async (decor: Decor[]) => { try { await postLayout(id, snap.layout.rooms, decor); await props.guard(async () => {})(); } catch (e) { props.say(e); } };
  const newId = () => `d-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  cbs.current.floorClick = (room, x, z) => {
    const r = +x.toFixed(2), zz = +z.toFixed(2);
    if (armed) saveDecor([...snap.layout.decor, { id: newId(), kind: armed, room, x: r, z: zz, rot: 0 }]);
    else if (selDecor) saveDecor(snap.layout.decor.map((d) => (d.id === selDecor ? { ...d, room, x: r, z: zz } : d)));
  };
  cbs.current.decorClick = (d) => { setArmed(null); setSelDecor(d === selDecor ? null : d); };
  useEffect(() => { if (!props.editing) { setArmed(null); setSelDecor(null); } }, [props.editing]);
  useEffect(() => { scene.current?.setEdit(props.editing, selDecor); }, [props.editing, selDecor, snap]);
  useEffect(() => { const k = (e: KeyboardEvent) => { if (e.key === "Escape") { setArmed(null); setSelDecor(null); } }; window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, []);
  useEffect(() => {
    const s = new OfficeScene(host.current!, { onHire: (c) => cbs.current.onHire(c), onPick: (a) => cbs.current.setSelected(a),
      onFloor: (room, x, z) => cbs.current.floorClick?.(room, x, z), onDecor: (d) => cbs.current.decorClick?.(d) });
    scene.current = s; return () => s.dispose();
  }, []);
  useEffect(() => { scene.current?.update(snap); }, [snap]);
  useEffect(() => { scene.current?.setNight(night); }, [night, snap?.layout.rooms.length]);
  const [text, setText] = useState("");
  const [chips, setChips] = useState<Chip[]>([]);
  const [busy, setBusy] = useState(false);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [wide, setWide] = useState(() => window.innerWidth >= 900);
  const [panelOpen, setPanelOpen] = useState(() => window.innerWidth >= 900);
  useEffect(() => { const f = () => setWide(window.innerWidth >= 900); window.addEventListener("resize", f); return () => window.removeEventListener("resize", f); }, []);
  const fileRef = useRef<HTMLInputElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const asks = pendingAsks(snap), active = activeTasks(snap), opts = targetOptions(snap);
  const thread = buildThread(snap, selected);
  const who = snap.layout.agents.find((a) => a.id === selected);
  const st = snap.agents[selected];
  useEffect(() => { bodyRef.current?.scrollTo({ top: 1e9 }); }, [thread.length, thread[thread.length - 1]?.text, selected]);

  const attach = async (files: File[]) => {
    setBusy(true);
    try {
      for (const f of files.slice(0, 4 - chips.length)) {
        const path = await uploadImage(id, f);
        setChips((c) => [...c, { name: f.name, path, url: URL.createObjectURL(f) }]);
      }
    } catch (e) { props.say(e); } finally { setBusy(false); }
  };
  const send = async () => {
    const bad = validateTask(text); if (bad) return props.say(new Error(bad));
    const full = chips.length ? `${text.trim()}\n\n[Attached images: ${chips.map((c) => c.path).join(", ")}]` : text;
    try { await postTask(id, selected === "manager" ? "auto" : selected, full); setText(""); setChips([]); } catch (e) { props.say(e); }
  };
  return (
    <>
      <div className="stage" ref={host} style={{ right: panelOpen && wide ? 360 : 0 }} />
      <div className="card left">
        {asks.map((t) => (
          <div className="card ask" key={t.id}><b>{snap.layout.agents.find((a) => a.id === t.agent)?.name ?? t.agent} asks you</b><p>{t.question}</p>
            <div className="row"><input value={answers[t.id] ?? ""} onChange={(e) => setAnswers({ ...answers, [t.id]: e.target.value })} placeholder="Your answer" onKeyDown={(e) => e.key === "Enter" && props.guard(() => postAnswer(id, t.id, answers[t.id] ?? ""))()} />
              <button className="btn primary" onClick={props.guard(() => postAnswer(id, t.id, answers[t.id] ?? ""))}>Send</button></div></div>
        ))}
        {active.length > 0 && <div className="card">{active.slice(0, 5).map((t) => (
          <div className="task" key={t.id}><i className={"dot " + (t.status === "running" ? "g" : "")} /><span title={t.task}>{snap.layout.agents.find((a) => a.id === t.agent)?.name}: {t.task}</span><button className="btn" onClick={props.guard(() => postCancel(id, t.id))}>✕</button></div>))}</div>}
      </div>
      {panelOpen ? (
        <div className="card panel">
          <div className="phead">
            <select value={selected} onChange={(e) => setSelected(e.target.value)}>{snap.layout.agents.map((a) => <option key={a.id} value={a.id}>{a.name} · {a.title}</option>)}</select>
            <button className="btn" onClick={() => setPanelOpen(false)} title="Hide">›</button>
          </div>
          {who && <div className="pmeta"><i className={"dot " + (st?.state === "working" ? "g" : "")} /> {st?.activity || st?.state || "idle"} · {st?.model} · {st?.effort}</div>}
          <div className="pbody" ref={bodyRef}>
            {thread.length === 0 && <p className="hint">Nothing yet. Write {who?.name ?? "them"} a message below.</p>}
            {thread.map((e) => (
              <div key={e.key} className={"bub " + e.kind}><b>{e.from}</b>
                <div className="txt">{e.text}</div>
                {e.images.length > 0 && <small>📎 {e.images.length} image{e.images.length > 1 ? "s" : ""}</small>}</div>
            ))}
          </div>
          {who && who.id !== "manager" && <button className="btn fire" onClick={() => { if (confirm(`Fire ${who.name}? Their room is emptied and their folder deleted.`)) props.guard(() => postFire(id, who.id))(); }}>Fire {who.name}</button>}
        </div>
      ) : <button className="btn showpanel" onClick={() => setPanelOpen(true)}>‹ Details</button>}
      {props.editing && (
        <div className="card msg tray">
          <div className="mrow">{DECOR.map(([k, label]) => <button key={k} className={"btn" + (armed === k ? " primary" : "")} onClick={() => { setSelDecor(null); setArmed(armed === k ? null : k); }}>{label}</button>)}</div>
          <div className="mrow"><span className="hint">{armed ? "Click a floor to place it." : selDecor ? "Click a floor to move it." : "Pick an item to place, or click one in the office to move or remove it. These are only decoration."}</span>
            {selDecor && <><button className="btn" onClick={() => saveDecor(snap.layout.decor.map((d) => (d.id === selDecor ? { ...d, rot: +(d.rot + Math.PI / 2).toFixed(4) } : d)))}>↻ Rotate</button>
              <button className="btn" onClick={() => { saveDecor(snap.layout.decor.filter((d) => d.id !== selDecor)); setSelDecor(null); }}>Remove</button></>}</div>
        </div>
      )}
      <div className="card msg" style={props.editing ? { display: "none" } : undefined}>
        {chips.length > 0 && <div className="chips">{chips.map((c) => <span key={c.path} className="chip"><img src={c.url} alt="" />{c.name}<button onClick={() => setChips(chips.filter((x) => x !== c))}>✕</button></span>)}</div>}
        <div className="mrow">
          <select value={selected} onChange={(e) => setSelected(e.target.value)}>{opts.map((o) => <option key={o.id} value={o.id === "auto" ? "manager" : o.id}>{o.label}</option>)}</select>
          <button className="btn" disabled={busy || chips.length >= 4} title="Attach image" onClick={() => fileRef.current?.click()}>{busy ? "…" : "📎"}</button>
          <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/gif,image/webp" multiple hidden onChange={(e) => { attach([...(e.target.files ?? [])]); e.target.value = ""; }} />
          <textarea value={text} onChange={(e) => setText(e.target.value)} placeholder={`Message ${who?.name ?? "your team"}…`}
            onPaste={(e) => { const f = [...e.clipboardData.files].filter((x) => x.type.startsWith("image/")); if (f.length) { e.preventDefault(); attach(f); } }}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
          <button className="btn primary" onClick={send}>Send</button>
        </div>
      </div>
    </>
  );
}

function HireDialog(p: { officeType: string; onClose: () => void; onHire: (role: string) => void }) {
  const [packs, setPacks] = useState<PackInfo[]>([]);
  useEffect(() => { getPacks().then(setPacks).catch(() => {}); }, []);
  const roles = packs.find((x) => x.id === p.officeType)?.roles ?? [];
  return (<div className="modal" onClick={p.onClose}><div className="dlg" onClick={(e) => e.stopPropagation()}><h3>Hire someone here</h3>
    <div className="roles">{roles.map((r) => <button key={r.id} className="btn" onClick={() => p.onHire(r.id)}>{r.title}</button>)}</div>
    {roles.length === 0 && <span className="err">No roles found for this office type.</span>}
    <button className="btn" onClick={p.onClose}>Cancel</button></div></div>);
}

function NewOfficeDialog(p: { onClose: () => void; onCreate: (name: string, pack: string, folder: string) => void }) {
  const [packs, setPacks] = useState<PackInfo[]>([]);
  const [name, setName] = useState(""), [pack, setPack] = useState("software"), [folder, setFolder] = useState("");
  useEffect(() => { getPacks().then((x) => { setPacks(x); if (x.length && !x.some((y) => y.id === "software")) setPack(x[0].id); }).catch(() => {}); }, []);
  const ok = name.trim() && folder.trim();
  return (<div className="modal" onClick={p.onClose}><div className="dlg" onClick={(e) => e.stopPropagation()}><h3>New office</h3>
    <label>Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="My studio" /></label>
    <label>Type<select value={pack} onChange={(e) => setPack(e.target.value)}>{packs.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}</select></label>
    <label>Project folder (the team works here)<input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="Full path to your project folder" /></label>
    <div style={{ display: "flex", gap: 8 }}><button className="btn primary" disabled={!ok} onClick={() => p.onCreate(name.trim(), pack, folder.trim())}>Create</button><button className="btn" onClick={p.onClose}>Cancel</button></div></div></div>);
}
