import collections, itertools, re, sys, threading, time
from events import append_event
from runner import extract_summary, clean_text

MAX_ASKS, MAX_DEPTH, SLEEP_AFTER, FULL_MAX_ASKS = 3, 2, 600.0, 30
PENDING_RE = re.compile(r'^\W*(pending|open|bekleyen)\b', re.I | re.M)  # a worker's summary lists what is left under such a line
HANDOFF_RE = re.compile(r'<handoff to="([a-z0-9-]{1,40})">(.*?)</handoff>', re.S)
MAX_HANDOFF_CHAIN = 4
MAX_REPORT_ROUNDS = 4  # how often one request may come back to the manager
ASSIGN_RE = re.compile(r'<assign to="([a-z0-9-]{1,40})">(.*?)</assign>', re.S)
LADDER_DEADLINE = 240.0


IDLE_PROMPT = ("The whole office is idle. An idle office is a failure: you own this project's progress and keep everyone busy. "
               "Look at <office_status>, the project brief and what is built, then pick the most valuable next steps toward the first release "
               "and the founder's goals (research on competitors and users, missing features, polish, tests, design gaps). "
               "Give every agent that can work a concrete task with an <assign> block (research tasks are fine: the agent writes findings to a file and lists what to build). "
               "Decide everything yourself; ask the founder with one short <ask to=\"user\"> only for money, publishing or deleting. Keep your visible text to two sentences.")


class Office:
    """Agent state + one worker thread per agent. run_task is never called under the lock."""

    def __init__(self, config, run_task, emit=append_event, clock=time.time, decide=None, learn=None, brief=None, status=None, review=None):
        self._run, self._emit, self._clock, self._decide, self._learn, self._brief = run_task, emit, clock, decide, learn, brief
        self._review = review
        self._auto = config.get("autopilot")
        self._paused, self._idle_since, self._idle_runs = False, None, collections.deque()
        self._status = status  # () -> text; the manager's own tasks start with it so it never has to say "I can't see"
        self._cfg = {a["id"]: a for a in config["agents"]}
        self._cv = threading.Condition()
        self._stop = False
        self._ids = itertools.count(1)
        self._tasks = {}
        self._gone = {}
        self._removed = set()  # fired agents: gone from _cfg, their last running task is wound down by the worker
        self._agents = {aid: self._new_agent_state() for aid in self._cfg}
        self._threads = [threading.Thread(target=self._work, args=(aid,), daemon=True) for aid in self._cfg]
        for t in self._threads:
            t.start()

    def _new_agent_state(self):
        return {"state": "idle", "activity": "", "walking_to": None, "tokens": {"written": 0, "cached": 0}, "session_id": "",
                "last_active": self._clock(), "pending": collections.deque(), "active": None, "resume": None}

    def add_agent(self, cfg):
        """Hire at run time: the agent gets its own worker thread."""
        with self._cv:
            aid = cfg["id"]
            if aid in self._cfg or aid in self._agents:
                raise ValueError(f"agent exists: {aid}")
            self._cfg[aid] = cfg
            self._agents[aid] = self._new_agent_state()
            t = threading.Thread(target=self._work, args=(aid,), daemon=True)
            self._threads.append(t)
            t.start()
            self._set(aid, "idle")

    def remove_agent(self, aid):
        """Fire at run time: queued and waiting tasks are cancelled; a running one ends as blocked when its run returns."""
        with self._cv:
            if aid == "manager" or aid not in self._cfg:
                raise ValueError(f"cannot remove agent: {aid}")
            for tid, t in list(self._tasks.items()):
                if t["agent"] == aid and t["status"] in ("queued", "waiting"):
                    self.cancel_task(tid)
            self._removed.add(aid)
            self._gone[aid] = self._cfg.pop(aid)
            proc = self._gone[aid].get("_proc")
            if proc is not None:
                try:
                    if proc.poll() is None:
                        proc.terminate()
                except OSError:
                    pass
            self._cv.notify_all()

    # ---- public API ----
    def submit(self, agent_id, task, origin, _parent=None, _depth=0, resume_session=None, _chain=0, _front=False, _root=None, _round=0):
        with self._cv:
            if agent_id not in self._cfg:
                raise ValueError(f"unknown agent: {agent_id}")
            tid = f"t{next(self._ids)}"
            self._tasks[tid] = {"id": tid, "agent": agent_id, "task": task, "origin": origin, "status": "queued",
                                "asks": 0, "depth": _depth, "parent": _parent, "waiting_on": None,
                                "session_id": resume_session or "", "result": None, "chain": _chain, "ts": self._clock(),
                                "root": _root, "round": _round}
            (self._agents[agent_id]["pending"].appendleft if _front else self._agents[agent_id]["pending"].append)(tid)
            self._cv.notify_all()
            return tid

    def answer(self, task_id, text):
        with self._cv:
            t = self._tasks.get(task_id)
            if not t or t["status"] != "waiting" or t["waiting_on"] != "user":
                raise ValueError(f"task {task_id} is not waiting for the user")
            t.update(status="queued", waiting_on=None)  # a repeat answer() now raises
            if self._learn and t.get("asked"):
                try:
                    self._learn(t["asked"], text)
                except Exception:
                    pass  # learning must never block an answer
            self._ev("reply", t["agent"], {"from": "user", "to": t["agent"], "task_id": task_id, "text": text})
            self._agents[t["agent"]]["resume"] = f"Reply from user: {text}"
            self._mgr_walk()
            self._cv.notify_all()

    def _mgr_walk(self):
        """Manager walks to the founder while a worker's escalated question is open; home when none is."""
        m = self._agents.get("manager")
        if m is None:
            return
        open_q = any(x["status"] == "waiting" and x["waiting_on"] == "user" and x["agent"] != "manager" for x in self._tasks.values())
        if open_q:
            m["walking_to"] = "user"
        elif m["walking_to"] == "user" and not any(x["status"] == "waiting" and x["waiting_on"] == "user" for x in self._tasks.values()):
            m["walking_to"] = None

    def wait_task(self, task_id, timeout=None):
        """Block until the task is done/error/blocked or waiting (on anyone); returns a copy. TimeoutError otherwise."""
        end = None if timeout is None else time.monotonic() + timeout
        with self._cv:
            while True:
                t = self._tasks.get(task_id)
                if t is None:
                    raise TimeoutError(f"unknown task {task_id}")
                if t["status"] in ("done", "error", "blocked", "cancelled") or t["status"] == "waiting":
                    return dict(t)
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    raise TimeoutError(f"task {task_id} still {t['status']}")
                self._cv.wait(left)

    def cancel_task(self, task_id):
        """End a waiting task as blocked so its worker slot is free; drop a task still in the queue. False otherwise."""
        with self._cv:
            t = self._tasks.get(task_id)
            if t and t["status"] == "queued" and task_id in self._agents[t["agent"]]["pending"]:
                self._agents[t["agent"]]["pending"].remove(task_id)
                t.update(status="cancelled", result="cancelled")
                self._ev("cancelled", t["agent"], {"task_id": task_id})
                p = t["parent"] and self._tasks[t["parent"]]
                if p and p["status"] == "waiting":  # an asker waiting on this task must not hang
                    reply = f'{t["agent"]} could not answer (cancelled)'
                    self._ev("reply", t["agent"], {"from": t["agent"], "to": p["agent"], "task_id": p["id"], "text": reply})
                    self._agents[p["agent"]]["resume"] = f'Reply from "{t["agent"]}": {reply}'
                self._cv.notify_all()
                return True
            if not t or t["status"] != "waiting":
                return False
            t["cancelled"] = True  # the founder stopped it: nothing to report back
            self._agents[t["agent"]]["resume"] = None  # drop a reply that raced in before the cancel
            self._end(t["agent"], task_id, "blocked", "cancelled")
            self._cv.notify_all()
            return True

    def emit(self, kind, agent_id, data):
        with self._cv:
            self._ev(kind, agent_id, data)

    def mark_sleeping(self, now):
        with self._cv:
            for aid, a in self._agents.items():
                if aid in self._removed:
                    continue
                if a["state"] == "idle" and now - a["last_active"] > SLEEP_AFTER:
                    self._set(aid, "sleeping")

    def snapshot(self):
        with self._cv:
            agents = {aid: {"state": a["state"], "activity": a["activity"], "walking_to": a["walking_to"],
                            "tokens": dict(a["tokens"]), "project": self._cfg[aid].get("project"),
                            "name": self._cfg[aid].get("name"), "role": self._cfg[aid].get("role"), "room": self._cfg[aid].get("room"),
                            "model": self._cfg[aid].get("model"), "effort": self._cfg[aid].get("effort"),
                            "session_id": a["session_id"]} for aid, a in self._agents.items() if aid in self._cfg}
            return {"agents": agents, "tasks": {tid: dict(t) for tid, t in self._tasks.items()},
                    "autopilot": {"enabled": bool(self._auto), "paused": self._paused}}

    def stop(self, timeout=1.0):
        with self._cv:
            self._stop = True
            self._cv.notify_all()
        for t in self._threads:
            t.join(timeout)

    # ---- internals (all called with the lock held, except _work's run) ----
    def _ev(self, kind, aid, data):
        try:
            self._emit(kind, aid, self._cfg.get(aid, {}).get("project", ""), data)
        except Exception as e:  # a failed log write must not kill a worker holding the lock
            print(f"event {kind} for {aid} not logged: {e}", file=sys.stderr)

    def _set(self, aid, state, **extra):
        self._agents[aid]["state"] = state
        self._ev("state", aid, {"state": state, **extra})

    def _work(self, aid):
        a = self._agents[aid]
        while True:
            with self._cv:
                while not self._stop and aid not in self._removed and a["resume"] is None and not (a["pending"] and a["active"] is None):
                    self._cv.wait()
                if self._stop or aid in self._removed:
                    return
                if a["resume"] is not None and a["active"] is None:
                    a["resume"] = None  # stale reply for a cancelled task
                    continue
                if a["resume"] is not None:
                    tid, prompt = a["active"], a["resume"]
                    a["resume"] = None
                    resume = self._tasks[tid]["session_id"] or None
                else:
                    tid = a["active"] = a["pending"].popleft()
                    prompt, resume = self._tasks[tid]["task"], self._tasks[tid]["session_id"] or None  # set only by resume_session
                self._tasks[tid].update(status="running", waiting_on=None)
                a["walking_to"] = None
                self._set(aid, "working", task_id=tid)
            if aid == "manager" and resume is None and self._status:
                try:
                    prompt = f"{self._status()}\n\n{prompt}"
                except Exception:
                    pass  # status is a help, never a blocker
            try:
                res = self._run(self._cfg.get(aid) or self._gone[aid], prompt, resume, lambda k, d: self._tool(aid, tid, k, d))
            except Exception as e:  # a crashing runner must not kill the worker thread
                res = {"ok": False, "error": f"runner crashed: {e}"}
            with self._cv:
                if aid in self._removed:
                    self._end(aid, tid, "blocked", "agent was removed")
                    return
                self._finish(aid, tid, res)
                self._cv.notify_all()

    def _tool(self, aid, tid, kind, data):
        with self._cv:
            if kind == "tool":
                self._agents[aid]["activity"] = f"{data.get('tool', '')} {data.get('target', '')}".strip()
            self._ev(kind, aid, {"task_id": tid, **data})

    def _finish(self, aid, tid, res):
        a, t = self._agents[aid], self._tasks[tid]
        u = res.get("usage") or {}
        a["tokens"]["written"] += u.get("input_tokens", 0) + u.get("output_tokens", 0)
        a["tokens"]["cached"] += u.get("cache_read_input_tokens", 0)
        if res.get("session_id"):  # failed runs report "", keep the last good one
            t["session_id"] = a["session_id"] = res["session_id"]
        a["activity"], a["last_active"] = "", self._clock()
        if not res.get("ok"):
            return self._end(aid, tid, "error", res.get("error") or "unknown error")
        q = res.get("ask")
        if not (isinstance(q, dict) and isinstance(q.get("to"), str) and isinstance(q.get("question"), str)):
            text = res.get("final_text", "")
            return self._end(aid, tid, "done", self._assign(text, t) if aid == "manager" else self._handoffs(aid, text, t))
        to, question = q["to"], q["question"]
        t["asks"] += 1
        limit = FULL_MAX_ASKS if self._cfg[aid].get("full") or self._cfg[aid].get("access") == "full" else MAX_ASKS  # a full agent talks with the founder, so it gets many more
        if t["asks"] > limit:
            return self._end(aid, tid, "blocked", f"more than {limit} asks in one task")
        if to == "user" and aid != "manager" and "manager" in self._cfg:
            to = "manager"  # workers never reach the founder directly: the manager decides or escalates
        if to == "user":
            return self._wait(aid, tid, to, question)
        mine = self._cfg[aid].get("project")
        if to not in self._cfg or self._cfg[to].get("project") != mine:  # other-project agents look unknown
            self._ev("error", aid, {"task_id": tid, "error": f"ask to unknown agent: {to}"})
            ok = sorted(i for i, c in self._cfg.items() if c.get("project") == mine and i != aid)
            a["resume"] = (f'Agent "{to}" does not exist. Valid ask targets: '
                           f'{", ".join(ok)}. Continue without it or ask a valid target.')
            return
        if to == "manager" and self._decide:  # every ask to the manager is gated by the ladder (categories enforced in code)
            self._wait(aid, tid, to, question)
            t["ladder"] = True
            threading.Thread(target=self._ladder, args=(aid, tid, question), daemon=True).start()
            return
        if t["depth"] >= MAX_DEPTH:
            return self._end(aid, tid, "blocked", f"ask chain deeper than {MAX_DEPTH}")
        if self._waits_on(to, aid):
            self._ev("error", aid, {"task_id": tid, "error": f"ask to {to} would deadlock"})
            a["resume"] = f'"{to}" is waiting on you and cannot answer now. Continue without asking {to}.'
            return
        self._wait(aid, tid, to, question)
        self.submit(to, f'Question from "{aid}": {clean_text(question, 1500)}\nReply with your answer as your final message.',
                    aid, _parent=tid, _depth=t["depth"] + 1, _front=True)  # a colleague's question goes before the rest of the queue

    def _ladder(self, aid, tid, question):
        """Own thread, never under the lock. Any failure escalates to the user; a stale result is dropped."""
        box = []

        def go():
            try:
                r = self._decide(clean_text(question, 1500))
                if not isinstance(r, dict):
                    raise ValueError("decide returned a non-dict")
                if self._brief and aid != "manager" and (r.get("escalate") == "user" or not isinstance(r.get("decision"), str)):
                    try:
                        r["brief"] = self._brief(aid, clean_text(question, 1500), str(r.get("reason", "")))
                    except Exception:
                        pass  # fall back to quoting the worker
            except Exception as e:
                r = {"escalate": "user", "reason": f"ladder failed: {str(e)[:150]}", "confidence": 0.0, "level": 4}
            box.append(r)
        w = threading.Thread(target=go, daemon=True)
        w.start()
        w.join(LADDER_DEADLINE)  # a blocked decide must not strand the question
        r = box[0] if box else {"escalate": "user", "reason": "ladder timed out", "confidence": 0.0, "level": 4}
        with self._cv:
            t = self._tasks[tid]
            if t["status"] != "waiting" or t["waiting_on"] != "manager" or not t.pop("ladder", False):
                return  # cancelled/ended meanwhile: discard, never set resume
            if r.get("escalate") == "user" or not isinstance(r.get("decision"), str):
                t["waiting_on"] = "user"
                t["asked"] = question
                self._ev("decision", aid, {"task_id": tid, "level": 4, "confidence": r.get("confidence", 0.0),
                                           "reason": clean_text(r.get("reason", ""), 300)})
                if aid == "manager":
                    self._ev("ask", aid, {"from": aid, "to": "user", "question": question, "task_id": tid})
                else:  # the manager takes it to the founder; the worker keeps waiting
                    self._ev("ask", "manager", {"from": "manager", "to": "user", "question": r.get("brief") or f"{aid} asks: {question}", "task_id": tid})
                    self._agents["manager"]["walking_to"] = "user"  # the manager walks to the founder's room
            else:
                text, level = extract_summary(self._assign(r["decision"], t)), r.get("level") if r.get("level") in (1, 2, 3) else 2
                t.update(status="queued", waiting_on=None)
                self._ev("decision", aid, {"task_id": tid, "level": level, "confidence": r.get("confidence", 0.0),
                                           "reason": clean_text(r.get("reason", ""), 300)})
                self._ev("reply", aid, {"from": "manager", "to": aid, "task_id": tid, "text": text,
                                        "decided_by": "ladder", "level": level})
                self._agents[aid]["resume"] = f'Reply from "manager": {text}'
            self._cv.notify_all()

    def set_autopilot_paused(self, paused):
        with self._cv:
            self._paused = bool(paused)
            self._idle_since = None

    def idle_tick(self, now):
        """The office never sits idle: when no task is queued, running or waiting for `idle_after` seconds, the manager is asked to
        find the next improvements and hand them out. At most `idle_per_hour` times an hour. No-op when paused or without an autopilot config."""
        cfg = self._auto
        with self._cv:
            if not cfg or self._paused or "manager" not in self._cfg:
                return
            if any(t["status"] in ("queued", "running", "waiting") for t in self._tasks.values()):
                self._idle_since = None
                return
            if self._idle_since is None:
                self._idle_since = now
            if now - self._idle_since < float(cfg.get("idle_after", 120)):
                return
            while self._idle_runs and now - self._idle_runs[0] > 3600:
                self._idle_runs.popleft()
            if len(self._idle_runs) >= int(cfg.get("idle_per_hour", 6)):
                return
            self._idle_runs.append(now)
            self._idle_since = None
            self.submit("manager", IDLE_PROMPT, "autopilot")

    def _follow_up(self, aid, t, text):
        """Autopilot: a worker's finished task that still lists open items goes to the manager, who decides, assigns the rest or asks
        the founder. Capped by `max_rounds` per chain so nothing loops. Off unless the config has an "autopilot" section."""
        cfg = self._auto
        if not cfg or self._paused or aid == "manager" or "manager" not in self._cfg or t.get("origin") == "review" or t["root"]:
            return
        summary = extract_summary(text)
        if not PENDING_RE.search(summary):
            return
        chain = t.get("chain", 0) + 1
        if chain > int(cfg.get("max_rounds", 4)):
            self._ev("autopilot", "manager", {"task_id": t["id"], "text": f"paused after {chain - 1} automatic rounds"})
            return
        prompt = (f'{aid} finished a task. Its summary:\n<summary>{clean_text(summary, 1200)}</summary>\n'
                  "Nothing may stay pending. For every open item: decide it yourself, or give it to the right agent with an <assign> block, "
                  "or (only if it needs money, publishing or deleting, or you are truly torn) ask the founder with one short <ask to=\"user\"> question. "
                  "If nothing is left, reply with one line.")
        self.submit("manager", prompt, "autopilot", _chain=chain)

    def _assign(self, text, src):
        """The manager hands work out with <assign to="id">task</assign> blocks. Valid ones become queued tasks (the lock is held);
        all of them are removed from the text. Only the manager's own project, never the manager or review agents, at most 5."""
        m = self._cfg.get("manager")
        ok = {i for i, c in self._cfg.items() if i != "manager" and c.get("room") != "review" and m and c.get("project") == m.get("project")}
        for to, task in ASSIGN_RE.findall(text)[:5]:
            task = task.strip()
            if to in ok and task and len(task) <= 4000:
                self.submit(to, task, "manager", _chain=src.get("chain", 0), _root=src["root"] or (src["id"] if src["agent"] == "manager" and src["origin"] in ("user", "router") else None),
                            _round=src["round"])
        return ASSIGN_RE.sub("", text).strip()

    def _handoffs(self, aid, text, src):
        """A worker hands part of its task to a colleague with <handoff to="id">task</handoff> blocks. Valid ones become queued tasks
        (the lock is held); all blocks are removed from the text. Same project, never itself, the manager or a review agent; at most 3."""
        me = self._cfg[aid]
        ok = {i for i, c in self._cfg.items() if i not in (aid, "manager") and c.get("room") != "review" and c.get("project") == me.get("project")}
        chain = src.get("chain", 0)
        if chain < MAX_HANDOFF_CHAIN:
            for to, task in HANDOFF_RE.findall(text)[:3]:
                task = task.strip()
                if to in ok and task and len(task) <= 4000:
                    self.submit(to, task, "handoff", _chain=chain + 1, _root=src["root"], _round=src["round"])
        return HANDOFF_RE.sub("", text).strip()

    def _start_review(self, aid, t, text):
        """A finished task of a `review_after` agent is scored in its own thread; the verdict goes to the manager, who assigns fixes."""
        cfg = self._cfg[aid]
        if not self._review or not cfg.get("review_after") or t.get("origin") == "review" or t.get("parent") or aid == "manager" or "manager" not in self._cfg:
            return
        if not any(c.get("room") == "review" and c.get("project") == cfg.get("project") for c in self._cfg.values()):
            return
        chain = t.get("chain", 0) + 1
        if chain > MAX_HANDOFF_CHAIN:
            return

        def go():
            try:
                r = self._review(aid, t["task"], text)
                fixes = "\n".join(f"- {f}" for f in r.get("fixes", [])) or "- none"
                self.submit("manager", f"Review of {aid}'s work: score {r['score']}/5. Fixes:\n{clean_text(fixes, 1500)}\n"
                            "Assign the fixes to the right colleague, or reply with one line if nothing is needed.", "review", _chain=chain)
            except Exception as e:
                self.emit("error", aid, {"task_id": t["id"], "error": f"review failed: {str(e)[:200]}"})
        threading.Thread(target=go, daemon=True).start()

    def _report_back(self, aid, t):
        """When the last worker task set in motion by one manager request ends, the manager gets every result once and decides the
        next step or closes the request. Without this a "designer first, then developer" plan stops after the designer."""
        root = t["root"]
        if not root or aid == "manager" or t["parent"] or t.get("cancelled") or self._stop or "manager" not in self._cfg:
            return
        family = [x for x in self._tasks.values() if x["root"] == root and not x["parent"]]
        if any(x["status"] in ("queued", "running", "waiting") for x in family):
            return
        if t["round"] >= MAX_REPORT_ROUNDS:
            self._ev("autopilot", "manager", {"task_id": t["id"], "text": f"paused after {MAX_REPORT_ROUNDS} rounds on one request"})
            return
        results = "\n".join(f'- {x["agent"]} ({x["status"]}): {clean_text(extract_summary(str(x["result"])), 600)}'
                            for x in family if x["agent"] != "manager" and x["round"] == t["round"])
        self.submit("manager", f'The founder asked:\n{clean_text(self._tasks[root]["task"], 1500)}\n\nThe work you handed out is back:\n{results}\n\n'
                    "Assign only what this request still needs, with <assign> blocks. If it is complete, assign nothing and tell "
                    "the founder the outcome in one or two sentences.", "report", _root=root, _round=t["round"] + 1)

    def _waits_on(self, start, target):
        """True if start == target or start's active task waits (transitively) on target."""
        seen, cur = set(), start
        while cur in self._agents and cur not in seen:
            if cur == target:
                return True
            seen.add(cur)
            active = self._agents[cur]["active"]
            cur = self._tasks[active]["waiting_on"] if active else None
        return False

    def _wait(self, aid, tid, to, question):
        self._tasks[tid].update(status="waiting", waiting_on=to, question=question)
        if to == "user":
            self._tasks[tid]["asked"] = question
        self._agents[aid]["walking_to"] = to
        self._set(aid, "waiting", task_id=tid)
        self._ev("ask", aid, {"from": aid, "to": to, "question": question, "task_id": tid})

    def _end(self, aid, tid, status, text):
        t = self._tasks[tid]
        t.update(status=status, result=text, waiting_on=None)
        self._mgr_walk()
        self._agents[aid]["active"] = None
        if status == "done":
            self._ev("done", aid, {"task_id": tid, "text": text})
        elif status == "error":
            self._ev("error", aid, {"task_id": tid, "error": text})
        self._set(aid, {"done": "idle"}.get(status, status), task_id=tid, **({"reason": text} if status == "blocked" else {}))
        if status == "done":
            self._follow_up(aid, t, text)
            self._start_review(aid, t, text)
        self._report_back(aid, t)
        p = t["parent"] and self._tasks[t["parent"]]
        if p and p["status"] == "waiting":  # a cancelled asker is not resumed; hand the answer (or the failure) back so the asker never hangs
            reply = extract_summary(text if status == "done" else f"{aid} could not answer ({status}): {text}")
            self._ev("reply", aid, {"from": aid, "to": p["agent"], "task_id": p["id"], "text": reply})
            self._agents[p["agent"]]["resume"] = f'Reply from "{aid}": {reply}'
