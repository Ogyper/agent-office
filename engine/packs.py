import json, os, re

from paths import PACKS_DIR

_ID = re.compile(r"^[a-z0-9-]{1,40}$")
_PLACEHOLDERS = ("name", "title", "project_folder", "roster", "office")
_TOKEN = re.compile(r"\{\{(\w+)\}\}")


def _pack_dir(pack_id):
    if not isinstance(pack_id, str) or not _ID.match(pack_id):
        raise ValueError(f"invalid pack id {pack_id!r}")
    return os.path.join(PACKS_DIR, pack_id)


def load_pack(pack_id):
    try:
        with open(os.path.join(_pack_dir(pack_id), "pack.json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise ValueError(f"unknown pack {pack_id!r}")


def list_packs():
    out = []
    for name in sorted(os.listdir(PACKS_DIR)):
        if os.path.isfile(os.path.join(PACKS_DIR, name, "pack.json")):
            p = load_pack(name)
            out.append({"id": p["id"], "title": p["title"], "description": p["description"]})
    return out


def get_role(pack, role_id):
    for r in pack["roles"]:
        if r["id"] == role_id:
            return r
    raise ValueError(f"unknown role {role_id!r}")


def render_role(pack_id, role_id, ctx):
    with open(os.path.join(_pack_dir(pack_id), role_id + ".md"), encoding="utf-8") as f:
        text = f.read()

    def fill(m):
        if m.group(1) not in _PLACEHOLDERS:
            raise ValueError(f"unknown placeholder {{{{{m.group(1)}}}}}")
        return str(ctx.get(m.group(1), ""))

    return _TOKEN.sub(fill, text)
