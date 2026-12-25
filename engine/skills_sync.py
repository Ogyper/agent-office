"""Copy the user's installed skills into opted-in agents' project skill folders (agents/<project>/<id>/.claude/skills/).
Only skills are copied: never hooks or settings. Run standalone (`python skills_sync.py`) or at server start."""
import glob, os, re, shutil, sys

MAX_SKILL_BYTES = 12 * 1024 * 1024  # ui-styling is 5.7 MB; raise further only if a needed skill is skipped
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


def _ver(v):
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-+]", v))


def discover(home):
    """{skill name: source dir}. User skills win; plugin skills come from the newest version dir of each plugin."""
    found = {}
    for md in sorted(glob.glob(os.path.join(glob.escape(home), ".claude", "skills", "*", "SKILL.md"))):
        d = os.path.dirname(md)
        if NAME_RE.match(os.path.basename(d)) and not os.path.islink(d):
            found.setdefault(os.path.basename(d), d)
    cache = os.path.join(home, ".claude", "plugins", "cache")
    plugins = {}  # plugin key (path up to version dir) -> {version: [skill dirs]}
    mds = [os.path.join(glob.escape(cache), "*", "*", "*", sub, "skills", "*", "SKILL.md") for sub in (".", ".claude")]
    for md in (m for pat in mds for m in glob.glob(pat)):  # fixed depth: ** would skip dot dirs
        d = os.path.dirname(md)
        parts = os.path.relpath(d, cache).split(os.sep)
        # canonical layout only: <marketplace>/<plugin>/<version>/[.claude/]skills/<name> (not docs/, .kiro/, .agents/ mirrors)
        base = parts[:-2]
        if base[-1:] == [".claude"]:
            base = base[:-1]
        if len(base) != 3 or parts[-2] != "skills" or any(p.startswith(".") for p in base) or os.path.islink(d):
            continue
        plugins.setdefault(tuple(base[:2]), {}).setdefault(base[2], []).append(d)
    for key in sorted(plugins):
        versions = plugins[key]
        for d in sorted(versions[max(versions, key=_ver)]):
            if NAME_RE.match(os.path.basename(d)):
                found.setdefault(os.path.basename(d), d)
    return found


def _files(src):
    """Regular files under src (symlinks skipped, never followed) and their total size."""
    out, total = [], 0
    for root, dirs, names in os.walk(src, followlinks=False):
        dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(root, x))]
        for n in names:
            p = os.path.join(root, n)
            if not os.path.islink(p):
                out.append(p)
                total += os.path.getsize(p)
    return out, total


def copy_skill(src, dest_root, name):
    """Copy one skill folder into dest_root/name; returns files copied, or None if skipped (too big)."""
    files, total = _files(src)
    if total > MAX_SKILL_BYTES:
        print(f"skills_sync: skipping {name}: {total} bytes over cap", file=sys.stderr)
        return None
    dest = os.path.join(dest_root, name)
    base, n = os.path.realpath(dest_root), 0
    for f in files:
        t = os.path.join(dest, os.path.relpath(f, src))
        if os.path.commonpath([base, os.path.realpath(t)]) != base:
            continue
        st = os.stat(f)
        if os.path.exists(t) and os.stat(t).st_size == st.st_size and int(os.stat(t).st_mtime) == int(st.st_mtime):
            continue
        os.makedirs(os.path.dirname(t), exist_ok=True)
        shutil.copy2(f, t)
        n += 1
    return n


def _fm_name(src):
    try:
        with open(os.path.join(src, "SKILL.md"), encoding="utf-8", errors="replace") as f:
            m = re.search(r"^name:\s*(\S+)\s*$", f.read(4000), re.M)
        return m.group(1).strip("'\"") if m else None
    except OSError:
        return None


def wanted(agent, found):
    """(selected {folder name: src}, missing names). "all" or a list matched by folder name or SKILL.md name.
    Review-room agents may opt in too (read-only tools are enforced elsewhere)."""
    opt = agent.get("skills")
    if not opt:
        return {}, []
    if opt == "all":
        return found, []
    if not isinstance(opt, list):
        return {}, []
    by_fm = {}
    for n, s in found.items():
        fm = _fm_name(s)
        if fm:
            by_fm.setdefault(fm, n)
    sel, missing = {}, []
    for n in opt:
        k = n if n in found else by_fm.get(n)
        if k:
            sel[k] = found[k]
        else:
            missing.append(n)
    return sel, missing


def _desc_len(src):
    try:
        with open(os.path.join(src, "SKILL.md"), encoding="utf-8", errors="replace") as f:
            m = re.search(r"^description:\s*(.*)$", f.read(8000), re.M)
        return len(m.group(1)) if m else 0
    except OSError:
        return 0


def sync(config, home=None):
    """Sync for every opted-in agent. Returns {agent id: {"skills": n, "listing_chars": n}}."""
    home = home or os.path.expanduser("~")
    found = discover(home)
    report = {}
    for a in config["agents"]:
        sel, missing = wanted(a, found)
        if missing:
            print(f"skills_sync: {a['id']}: not installed: {', '.join(map(str, missing))}", file=sys.stderr)
        if not sel or not a.get("folder"):
            continue
        dest_root = os.path.join(a["folder"], ".claude", "skills")
        os.makedirs(dest_root, exist_ok=True)
        done = [n for n, s in sel.items() if copy_skill(s, dest_root, n) is not None]
        report[a["id"]] = {"skills": len(done), "listing_chars": sum(len(n) + _desc_len(sel[n]) for n in done),
                        "missing": missing}
    return report


if __name__ == "__main__":
    from config import load_config
    root = os.path.dirname(os.path.abspath(__file__))
    for aid, r in sync(load_config(os.path.join(root, "office.config.json"))).items():
        print(f"{aid}: {r['skills']} skills, ~{r['listing_chars']} chars of skill listing")
