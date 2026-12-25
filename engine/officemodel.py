import json, os, re, tempfile

ROOM_KINDS = ("founder", "manager", "work", "meeting", "lounge", "kitchen", "restroom", "game", "empty")
DECOR_KINDS = ("plant", "lamp", "shelf", "rug", "sofa", "beanbag", "table")  # purely decorative: no effect on the agents
ROOM_SIZE = 7  # decor positions are room-local, 0..ROOM_SIZE
PET_COATS = ("grey", "white-tabby")
GRID_COLS = 4
CELL_LIMIT = 8  # rooms may sit anywhere in -8..8 on both axes
ID_RE = re.compile(r"^[a-z0-9-]{1,40}$")


def _id(value, what):
    if not isinstance(value, str) or not ID_RE.match(value):
        raise ValueError(f"{what}: invalid id {value!r}")
    return value


def validate_office(data):
    if not isinstance(data, dict):
        raise ValueError("office: not an object")
    for key in ("office", "agents", "rooms"):
        if not isinstance(data.get(key), dict if key == "office" else list):
            raise ValueError(f"missing or invalid field: {key}")
    _id(data["office"].get("id"), "office.id")
    for k in ("name", "type", "project_folder"):
        if not isinstance(data["office"].get(k), str) or not data["office"][k]:
            raise ValueError(f"office.{k} must be a non-empty string")
    for key in ("decor", "pets"):
        data.setdefault(key, [])
        if not isinstance(data[key], list):
            raise ValueError(f"{key} must be a list")
    for key in ("agents", "rooms", "decor", "pets"):
        if not all(isinstance(x, dict) for x in data[key]):
            raise ValueError(f"{key}: every entry must be an object")
    for a in data["agents"]:
        for k in ("name", "role", "model", "effort", "room"):
            if not isinstance(a.get(k), str) or not a[k]:
                raise ValueError(f"agent {a.get('id')}: {k} must be a non-empty string")
    agent_ids = {_id(a.get("id"), "agents.id") for a in data["agents"]}
    if len(agent_ids) != len(data["agents"]):
        raise ValueError("agents: duplicate id")
    room_ids, cells = set(), set()
    for r in data["rooms"]:
        _id(r.get("id"), "rooms.id")
        if r["id"] in room_ids:
            raise ValueError("rooms: duplicate id")
        room_ids.add(r["id"])
        if r.get("kind") not in ROOM_KINDS:
            raise ValueError(f"rooms: bad kind {r.get('kind')!r}")
        cell = (r.get("col"), r.get("row"))
        if not all(isinstance(c, int) and not isinstance(c, bool) and -CELL_LIMIT <= c <= CELL_LIMIT for c in cell) or cell in cells:
            raise ValueError(f"rooms: bad or duplicate cell {cell}")
        cells.add(cell)
        if r.get("agent") is not None and r["agent"] not in agent_ids:
            raise ValueError(f"rooms: unknown agent {r['agent']!r}")
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    decor_ids = set()
    for d in data["decor"]:
        _id(d.get("id"), "decor.id")
        if d["id"] in decor_ids or d.get("kind") not in DECOR_KINDS or d.get("room") not in room_ids:
            raise ValueError(f"decor {d.get('id')!r}: duplicate id, unknown kind or unknown room")
        decor_ids.add(d["id"])
        if not (num(d.get("x")) and num(d.get("z")) and num(d.get("rot"))) or not (0 <= d["x"] <= ROOM_SIZE and 0 <= d["z"] <= ROOM_SIZE):
            raise ValueError(f"decor {d['id']}: x, z (0..{ROOM_SIZE}) and rot must be numbers")
    for p in data.get("pets", []):
        if p.get("coat") not in PET_COATS:
            raise ValueError(f"pets: bad coat {p.get('coat')!r}")
    return data


def load_office(path):
    try:
        with open(path, encoding="utf-8") as f:
            return validate_office(json.load(f))
    except json.JSONDecodeError as e:
        raise ValueError(f"{path}: not valid JSON ({e})")


def save_office(path, data):
    validate_office(data)
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def next_free_cell(rooms, cols=GRID_COLS):
    used = {(r["col"], r["row"]) for r in rooms}
    i = 0
    while (i % cols, i // cols) in used:
        i += 1
    return (i % cols, i // cols)


def open_slots(rooms):
    """Free cells beside (right) or in front of (toward the viewer) a room, ordered top-to-bottom, left-to-right.
    Never behind or left of the building: the tall back and left walls would hide a room placed there."""
    used = {(r["col"], r["row"]) for r in rooms}
    out = {(c + dc, r + dr) for c, r in used for dc, dr in ((1, 0), (0, 1))} - used
    return sorted(
        ((c, r) for c, r in out if abs(c) <= CELL_LIMIT and abs(r) <= CELL_LIMIT), key=lambda x: (x[1], x[0]))


def bounds(rooms):
    if not rooms:
        return (0, 0)
    return (max(r["col"] for r in rooms) + 1, max(r["row"] for r in rooms) + 1)


def move_room(rooms, room_id, col, row):
    room = next((r for r in rooms if r["id"] == room_id), None)
    if room is None:
        raise ValueError(f"unknown room {room_id!r}")
    other = next((r for r in rooms if r is not room and (r["col"], r["row"]) == (col, row)), None)
    if other:
        other["col"], other["row"] = room["col"], room["row"]
    room["col"], room["row"] = col, row
