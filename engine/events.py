import json, os, threading, time

EVENTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "events.jsonl")
MAX_BYTES = 5 * 1024 * 1024  # rotate to events.1.jsonl (one old file kept)
TAIL_BYTES = 256 * 1024
_lock = threading.Lock()
_last_id = None  # None = not yet read from disk


def _rotated():
    return EVENTS_PATH[:-len(".jsonl")] + ".1.jsonl"


def tail_lines(path, max_bytes=TAIL_BYTES):
    """Complete lines from the last max_bytes of a file (a partial first line is dropped)."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - max_bytes))
            data = f.read()
            cut = size > max_bytes
    except FileNotFoundError:
        return []
    lines = data.decode("utf-8", "replace").splitlines()
    return lines[1:] if cut else lines


def read_events(last):
    if last <= 0:
        return []
    out = []
    for l in tail_lines(EVENTS_PATH)[-last:]:
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out


def _last_disk_id():
    for path in (EVENTS_PATH, _rotated()):
        for l in reversed(tail_lines(path)):
            try:
                return json.loads(l)["id"]
            except (ValueError, KeyError, TypeError):
                pass
    return 0


def append_event(kind, agent, project, data):
    global _last_id
    with _lock:
        if _last_id is None:
            _last_id = _last_disk_id()
        _last_id += 1
        ev = {"id": _last_id, "ts": time.time(), "kind": kind, "agent": agent, "project": project, "data": data}
        os.makedirs(os.path.dirname(EVENTS_PATH), exist_ok=True)
        try:
            if os.path.getsize(EVENTS_PATH) >= MAX_BYTES:
                os.replace(EVENTS_PATH, _rotated())
        except OSError:
            pass  # missing file, or a reader holds it open on Windows: rotate next time
        with open(EVENTS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev) + "\n")
        return ev


class EventLog:
    """An append-only event log in its own file: one per office. Ids continue across restarts; one old file is kept on rotation."""

    def __init__(self, path):
        self.path, self._lock, self._last = path, threading.Lock(), None

    def _rotated(self):
        return self.path[:-len(".jsonl")] + ".1.jsonl"

    def append(self, kind, agent, project, data):
        with self._lock:
            if self._last is None:
                self._last = 0
                for path in (self.path, self._rotated()):
                    ids = [json.loads(l).get("id") for l in reversed(tail_lines(path)) if l.startswith("{")]
                    if ids and isinstance(ids[0], int):
                        self._last = ids[0]
                        break
            self._last += 1
            ev = {"id": self._last, "ts": time.time(), "kind": kind, "agent": agent, "project": project, "data": data}
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            try:
                if os.path.getsize(self.path) >= MAX_BYTES:
                    os.replace(self.path, self._rotated())
            except OSError:
                pass
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev) + "\n")
            return ev

    def read(self, last):
        out = []
        for l in tail_lines(self.path)[-last:] if last > 0 else []:
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
        return out


def pid_alive(pid):
    if pid <= 0:
        return False
    if os.name == "nt":  # os.kill(pid, 0) would send CTRL_C_EVENT on Windows
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def acquire_lock(path, alive=pid_alive, pid=None):
    """Single-instance guard: pid lock file. RuntimeError if a live process holds it; a stale lock is taken over."""
    pid = pid or os.getpid()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for _ in range(3):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                with open(path) as f:
                    other = int(f.read().strip() or 0)
            except (OSError, ValueError):
                other = 0
            if other and other != pid and alive(other):
                raise RuntimeError(f"Agent Office is already running (pid {other}); stop it first")
            try:
                os.remove(path)
            except OSError:
                pass
            continue
        with os.fdopen(fd, "w") as f:
            f.write(str(pid))
        return
    raise RuntimeError(f"cannot acquire {path}")


def release_lock(path, pid=None):
    try:
        with open(path) as f:
            if int(f.read().strip() or 0) != (pid or os.getpid()):
                return
        os.remove(path)
    except (OSError, ValueError):
        pass
