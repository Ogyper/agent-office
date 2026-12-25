import os, re, shutil, threading

import officemodel as om
import packs
from config import READONLY_TOOLS

_create_lock = threading.Lock()
REVIEW_ROLES = {"reviewer", "factchecker"}
WORKER_TOOLS = ["Read", "Write", "Edit", "Glob", "Grep", "Skill", "WebSearch", "NotebookEdit", "Bash"]


def _slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:30].strip("-")
    return s or "office"


def _unique(base, taken):
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def _roster(office, skip=None):
    lines = [f"- {a['id']}: {a['name']}, {a.get('title', a['role'])}" for a in office["agents"] if a["id"] != skip]
    return "\n".join(lines) or "(nobody else yet)"


def _write_template(office, office_dir, agent):
    ctx = {"name": agent["name"], "title": agent["title"], "project_folder": office["office"]["project_folder"],
           "roster": _roster(office, agent["id"]), "office": office["office"]["name"]}
    folder = os.path.join(office_dir, "agents", agent["id"])
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "CLAUDE.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(packs.render_role(office["office"]["type"], agent["role"], ctx))


def _refresh_all(office, office_dir):
    """The team changed: every agent's CLAUDE.md gets the new roster, so colleagues know each other's ids."""
    for a in office["agents"]:
        _write_template(office, office_dir, a)


def _save(office, office_dir):
    om.save_office(os.path.join(office_dir, "office.json"), office)


def _new_agent(office, role, reserved=()):
    pack = packs.load_pack(office["office"]["type"])
    spec = packs.get_role(pack, role)
    ids = {a["id"] for a in office["agents"]} | set(reserved)
    used = {a["name"] for a in office["agents"]}
    name = next((n for n in spec["names"] if n not in used), None) or _unique(spec["names"][0], used)
    return {"id": _unique(role, ids), "name": name, "role": role, "title": spec["title"], "model": spec["model"],
            "effort": spec["effort"], "access": "restricted"}


def _taken_names(offices_dir):
    out = set()
    for d in os.listdir(offices_dir):
        try:
            out.add(om.load_office(os.path.join(offices_dir, d, "office.json"))["office"]["name"].lower())
        except (OSError, ValueError):
            pass
    return out


def create_office(name, pack_id, project_folder, offices_dir):
    with _create_lock:  # the name and id checks and the folder creation must not interleave
        return _create_office(name, pack_id, project_folder, offices_dir)


def _create_office(name, pack_id, project_folder, offices_dir):
    name = str(name).strip()
    if not name:
        raise ValueError("office name is empty")
    packs.load_pack(pack_id)  # validates the id
    project_folder = os.path.abspath(project_folder)
    if not os.path.isdir(project_folder):
        raise ValueError(f"project folder is not a directory: {project_folder}")
    os.makedirs(offices_dir, exist_ok=True)
    taken, base, n = _taken_names(offices_dir), name, 1
    while name.lower() in taken:  # same name twice: the second one becomes "name 2", then "name 3"
        n += 1
        name = f"{base} {n}"
    oid = _unique(_slug(name), set(os.listdir(offices_dir)))
    office_dir = os.path.join(offices_dir, oid)
    mgr_role = next(r for r in packs.load_pack(pack_id)["roles"] if r.get("manager"))["id"]
    office = {"office": {"id": oid, "name": name, "type": pack_id, "project_folder": project_folder, "look": "day", "quality": "high"},
              "agents": [], "rooms": [], "decor": [], "pets": [
                  {"id": "malibu", "coat": "grey", "name": "Malibu", "home": "room-1"},
                  {"id": "freak", "coat": "white-tabby", "name": "Freak", "home": "room-1"}]}
    agent = _new_agent(office, mgr_role)
    agent["id"], agent["room"] = "manager", "room-1"
    office["agents"].append(agent)
    office["rooms"].append({"id": "room-0", "kind": "founder", "col": 0, "row": 0})  # the user's own room
    office["rooms"].append({"id": "room-1", "kind": "manager", "col": 1, "row": 0, "agent": "manager"})
    _write_template(office, office_dir, agent)
    _save(office, office_dir)
    return office


def ensure_founder(office):
    """Offices made before the founder room existed get one, next to the manager. Returns True if it changed anything."""
    if any(r["kind"] == "founder" for r in office["rooms"]):
        return False
    mgr = next((r for r in office["rooms"] if r["kind"] == "manager"), None) or office["rooms"][0]
    free = set(om.open_slots(office["rooms"]))
    near = [c for c in ((mgr["col"] + 1, mgr["row"]), (mgr["col"], mgr["row"] + 1)) if c in free]
    col, row = (near or sorted(free, key=lambda c: (c[1], c[0])))[0]
    ids = {r["id"] for r in office["rooms"]}
    office["rooms"].append({"id": _unique("room-0", ids), "kind": "founder", "col": col, "row": row})
    return True


def hire(office, office_dir, role_id, reserved=(), cell=None):
    if role_id in ("manager",) or any(r.get("manager") and r["id"] == role_id for r in packs.load_pack(office["office"]["type"])["roles"]):
        raise ValueError("the office already has its manager")
    if cell is not None:
        cell = tuple(cell)
        if cell not in om.open_slots(office["rooms"]):
            raise ValueError(f"cell {cell} is taken or does not touch an existing room")
    agent = _new_agent(office, role_id, reserved)
    vacated = None if cell else next((r for r in office["rooms"] if r.get("vacated") and not r.get("agent")), None)
    if vacated:
        vacated.pop("vacated")
        vacated.update(kind="work", agent=agent["id"])
        agent["room"] = vacated["id"]
    else:
        col, row = cell or om.next_free_cell(office["rooms"])
        if (col, row) not in om.open_slots(office["rooms"]):
            col, row = om.open_slots(office["rooms"])[0]
        ids = {r["id"] for r in office["rooms"]}
        rid = _unique(f"room-{len(ids) + 1}", ids)
        office["rooms"].append({"id": rid, "kind": "work", "col": col, "row": row, "agent": agent["id"]})
        agent["room"] = rid
    office["agents"].append(agent)
    _refresh_all(office, office_dir)
    _save(office, office_dir)
    return agent


def fire(office, office_dir, agent_id):
    if agent_id == "manager":
        raise ValueError("the manager cannot be fired")
    agent = next((a for a in office["agents"] if a["id"] == agent_id), None)
    if agent is None:
        raise ValueError(f"unknown agent {agent_id!r}")
    office["agents"].remove(agent)
    for r in office["rooms"]:
        if r.get("agent") == agent_id:
            r.pop("agent")
            r.update(kind="empty", vacated=True)
    agents_dir = os.path.realpath(os.path.join(office_dir, "agents"))
    folder = os.path.realpath(os.path.join(agents_dir, agent_id))
    if os.path.dirname(folder) == agents_dir:
        shutil.rmtree(folder, ignore_errors=True)
    _refresh_all(office, office_dir)
    _save(office, office_dir)


def to_engine_config(office, office_dir):
    oid = office["office"]["id"]
    agents = []
    pack = packs.load_pack(office["office"]["type"])
    for a in office["agents"]:
        review = a["role"] in REVIEW_ROLES
        agents.append({
            "id": a["id"], "name": a["name"], "role": a.get("title", a["role"]),
            "room": "office" if a["id"] == "manager" else ("review" if review else "work"),
            "project": oid, "folder": os.path.join(office_dir, "agents", a["id"]),
            "model": a["model"], "effort": a["effort"], "access": a.get("access", "restricted"),
            "review_after": bool(office["office"].get("auto_review") and packs.get_role(pack, a["role"]).get("review_after")),
            "allowed_tools": [] if a["id"] == "manager" else (sorted(READONLY_TOOLS) if review else list(WORKER_TOOLS)),
            "extra_folders": [office["office"]["project_folder"]]})
    cfg = {"office": {"name": office["office"]["name"], "port": 8800}, "forbidden_folders": [],
           "projects": [{"id": oid, "name": office["office"]["name"]}], "agents": agents,
           "router": {"model": "haiku", "effort": "low"},
            "decisions": {"ask_user_for": ["money", "publishing", "deleting"], "uncategorised_min": 0.7,
                          "manager_final": 0.45, "model_judges": True, "read_folders": []}}
    if office["office"].get("autopilot"):  # off by default: the idle loop spends the user's tokens on its own
        cfg["autopilot"] = {"max_rounds": 4, "idle_after": 120, "idle_per_hour": 6}
    return cfg
