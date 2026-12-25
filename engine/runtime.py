import copy, functools, os, threading

import events, hire, officemodel as om, packs, review, runner, server
from state import Office

SWEEP_EVERY = 15.0


class OfficeRuntime:
    """One office: its office.json, its Office (workers), its own event log. Hire and fire change all of them live."""

    def __init__(self, office_dir, run_task=None):
        self.dir = office_dir
        self.data = om.load_office(os.path.join(office_dir, "office.json"))
        if hire.ensure_founder(self.data):
            om.save_office(os.path.join(office_dir, "office.json"), self.data)
        self.log = events.EventLog(os.path.join(office_dir, "events.jsonl"))
        self.events_path = self.log.path  # read by the SSE handler
        self.subs, self.subs_lock = set(), threading.Lock()
        self._lock = threading.RLock()
        self._fired = set()
        self._stop = threading.Event()
        run = run_task or self._real_runner()
        self.office = Office(hire.to_engine_config(self.data, self.dir), run_task=run, emit=self.log.append,
                             status=self._status, review=self._review)
        threading.Thread(target=self._sweep, daemon=True).start()

    # ---- helpers ----
    @staticmethod
    def _real_runner():
        try:
            return functools.partial(runner.run_task, claude_path=runner.find_claude({}))
        except RuntimeError as e:  # e.g. only a .cmd shim: the office still opens, tasks fail with this message
            msg = str(e)
            return lambda agent, task, resume, on_event: {"session_id": "", "final_text": "", "ask": None, "usage": {},
                                                          "ok": False, "error": msg}

    def _config(self):
        return hire.to_engine_config(self.data, self.dir)

    def _status(self):
        return server.office_status(self._config(), self.log.read(600))

    def _review(self, aid, task, result):
        with self._lock:
            rid = next((a["id"] for a in self.data["agents"] if a["role"] in hire.REVIEW_ROLES), None)
        if rid is None:
            raise ValueError("no reviewer in this office")
        return review.review_once(self.office, rid, task, result)

    def _sweep(self):
        import time
        while not self._stop.wait(SWEEP_EVERY):
            try:
                self.office.mark_sleeping(time.time())
                self.office.idle_tick(time.time())
            except Exception as e:  # a sweep must never kill the thread
                print(f"sweeper error: {e}")

    def _ids(self):
        with self._lock:
            return {a["id"] for a in self.data["agents"]}

    # ---- API ----
    def snapshot(self):
        with self._lock:
            layout = copy.deepcopy({k: self.data[k] for k in ("office", "agents", "rooms", "decor", "pets")})
        return {**self.office.snapshot(), "projects": [{"id": self.data["office"]["id"], "name": self.data["office"]["name"]}],
                "layout": layout}

    def submit(self, agent, task):
        agent = "manager" if agent == "auto" else agent
        if agent not in self._ids():
            raise ValueError(f"unknown agent: {agent}")
        return [self.office.submit(agent, task, origin="user")]

    def answer(self, task_id, text):
        self.office.answer(task_id, text)

    def cancel(self, task_id):
        return self.office.cancel_task(task_id)

    def hire(self, role_id, cell=None):
        with self._lock:
            agent = hire.hire(self.data, self.dir, role_id, reserved=self._fired, cell=cell)
            cfg = next(a for a in self._config()["agents"] if a["id"] == agent["id"])
            self.office.add_agent(cfg)
            return dict(agent)

    def fire(self, agent_id):
        with self._lock:
            self.office.remove_agent(agent_id)  # ValueError for the manager or an unknown id, before anything is deleted
            self._fired.add(agent_id)  # a live Office keeps the old id, so a new hire must not reuse it
            hire.fire(self.data, self.dir, agent_id)

    def save_layout(self, rooms, decor):
        with self._lock:
            new = copy.deepcopy(self.data)
            new["rooms"], new["decor"] = rooms, decor
            om.validate_office(new)
            by_room = {r["id"]: r.get("agent") for r in rooms}
            for a in new["agents"]:
                if by_room.get(a.get("room")) != a["id"]:
                    raise ValueError(f"layout must keep {a['id']} in its room")
            om.save_office(os.path.join(self.dir, "office.json"), new)
            self.data = new

    def stop(self):
        self._stop.set()
        self.office.stop()


class Registry:
    def __init__(self, offices_dir, run_task=None):
        self.dir, self._run, self._open, self._lock = offices_dir, run_task, {}, threading.Lock()

    def list(self):
        out = []
        for name in sorted(os.listdir(self.dir)) if os.path.isdir(self.dir) else []:
            try:
                d = om.load_office(os.path.join(self.dir, name, "office.json"))
            except (OSError, ValueError):
                continue
            out.append({"id": d["office"]["id"], "name": d["office"]["name"], "type": d["office"]["type"], "agents": len(d["agents"])})
        return out

    def get(self, office_id):
        if not isinstance(office_id, str) or not om.ID_RE.match(office_id):
            raise KeyError(office_id)
        with self._lock:
            if office_id not in self._open:
                path = os.path.join(self.dir, office_id)
                if not os.path.isfile(os.path.join(path, "office.json")):
                    raise KeyError(office_id)
                self._open[office_id] = OfficeRuntime(path, self._run)
            return self._open[office_id]

    def create(self, name, pack_id, project_folder):
        data = hire.create_office(name, pack_id, project_folder, self.dir)
        return self.get(data["office"]["id"])

    def stop(self):
        with self._lock:
            for rt in self._open.values():
                rt.stop()
            self._open.clear()
