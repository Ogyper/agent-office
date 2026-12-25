import json, os, re

ID_RE = re.compile(r"^[a-z0-9-]{1,40}$")
READONLY_TOOLS = {"Read", "Glob", "Grep", "Skill"}  # the only tools a review-room agent may hold


def reviewer_ok(agent):
    """A reviewer may only hold read-only tools (bare names)."""
    t = agent.get("allowed_tools") or []
    return isinstance(t, list) and all(x in READONLY_TOOLS for x in t)


def _check_mcp(a):
    """agent["mcp"] = {server: {"command": str, "args": [str], "tools": [tool names]}}; reviewers get none."""
    if a.get("browser") and a.get("room") == "review":
        raise ValueError(f"agent {a['id']}: review agents may not use the browser launcher")
    mcp = a.get("mcp")
    if mcp is None:
        return
    if a.get("room") == "review" or not isinstance(mcp, dict):
        raise ValueError(f"agent {a['id']}: mcp not allowed or malformed")
    for n, s in mcp.items():
        ok = (ID_RE.fullmatch(n) and isinstance(s, dict) and isinstance(s.get("command"), str)
              and isinstance(s.get("args", []), list) and isinstance(s.get("tools"), list) and s["tools"]
              and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_]+", x) for x in s["tools"]))
        if not ok:
            raise ValueError(f"agent {a['id']}: bad mcp server {n!r} (needs command, args, non-empty tools)")


def _inside(path, parent):
    path, parent = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(parent))
    return path == parent or path.startswith(parent + os.sep)


def project_of(config, agent_id):
    return next((a.get("project") for a in config["agents"] if a["id"] == agent_id), None)


def resolve_project(config, project=None):
    """Project id a request runs in. None = config has no projects (no filtering). ValueError if unknown or empty.
    Absent project -> first project that has agents (backward compat)."""
    ids = [p["id"] for p in config.get("projects") or []]
    if not ids:
        return None
    staffed = [i for i in ids if any(a.get("project") == i for a in config["agents"])]
    if project is None:
        if not staffed:
            raise ValueError("no project has agents yet")
        return staffed[0]
    if project not in ids:
        raise ValueError(f"unknown project: {project!r}")
    if project not in staffed:
        name = next(p.get("name", project) for p in config["projects"] if p["id"] == project)
        raise ValueError(f"{name} has no agents yet")
    return project


def load_config(path):
    path = os.path.abspath(path)
    root = os.path.dirname(path)
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    banned = [os.path.join(root, b) for b in cfg.get("forbidden_folders", [])]  # abs paths pass through join
    seen, pids = set(), {p["id"] for p in cfg.get("projects") or []}
    for a in cfg["agents"]:
        if a.get("id") in seen:
            raise ValueError(f"duplicate agent id: {a['id']} (ids are unique across all projects)")
        seen.add(a.get("id"))
        if pids and a.get("project") not in pids:
            raise ValueError(f"agent {a.get('id')} has unknown project {a.get('project')!r}")
        if not isinstance(a.get("id"), str) or not ID_RE.fullmatch(a["id"]):
            raise ValueError(f"bad agent id: {a.get('id')!r}")
        folder = os.path.join(root, a.get("folder") or os.path.join("agents", a.get("project") or "", a["id"]))
        if any(_inside(folder, b) for b in banned):
            raise ValueError(f"forbidden folder for {a['id']}: {folder}")
        if a.get("room") == "review" and not reviewer_ok(a):
            raise ValueError(f"review agent {a['id']} may only use {sorted(READONLY_TOOLS)}")
        _check_mcp(a)
        extra = [os.path.normpath(os.path.join(root, f)) for f in a.get("extra_folders") or []]
        for f in extra:
            if any(_inside(f, b) for b in banned) or not os.path.isdir(f):
                raise ValueError(f"bad extra folder for {a['id']}: {f}")
        if extra:
            a["extra_folders"] = extra
        os.makedirs(folder, exist_ok=True)
        a["folder"], a["root"] = folder, root
    return cfg
