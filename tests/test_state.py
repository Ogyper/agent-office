import json, threading, time, unittest
from state import Office

CFG = {"agents": [
    {"id": "manager", "role": "Manager", "room": "office", "project": "p", "folder": ".", "model": "opus"},
    {"id": "developer", "role": "Developer", "room": "dev", "project": "p", "folder": ".", "model": "sonnet"},
    {"id": "designer", "role": "Designer", "room": "dev", "project": "p", "folder": ".", "model": "sonnet"},
]}


NOMGR = {"agents": [a for a in CFG["agents"] if a["id"] != "manager"]}  # no manager: workers may ask the founder directly


def res(text="ok", ask=None, sid="s", ok=True, error=None, usage=None):
    return {"session_id": sid, "final_text": text, "ask": ask, "usage": usage or {}, "ok": ok, "error": error}


def ask(to, q="?"):
    return {"to": to, "question": q}


class FakeRunner:
    """Per-agent scripted results; a result may be a threading.Event-gated callable."""
    def __init__(self, script):
        self.script, self.calls, self.lock = {k: list(v) for k, v in script.items()}, [], threading.Lock()

    def __call__(self, agent, task, resume, on_event):
        with self.lock:
            self.calls.append((agent["id"], task, resume))
            r = self.script[agent["id"]].pop(0)
        return r(on_event) if callable(r) else r


def wait_for(pred, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.005)
    return False


class OfficeTest(unittest.TestCase):
    def make(self, script, clock=lambda: 0.0, cfg=None):
        self.events, self.runner = [], FakeRunner(script)
        o = Office(cfg or CFG, run_task=self.runner, emit=lambda k, a, p, d: self.events.append((k, a, d)), clock=clock)
        self.addCleanup(o.stop)
        return o

    def st(self, o, aid):
        return o.snapshot()["agents"][aid]["state"]

    def tstatus(self, o, tid):
        return o.snapshot()["tasks"][tid]["status"]

    def kinds(self, kind):
        return [e for e in self.events if e[0] == kind]

    def test_plain_task_done_and_tokens(self):
        u = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100}
        o = self.make({"developer": [res("hi", usage=u, sid="s1")]})
        tid = o.submit("developer", "do it", "user")
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "done"))
        a = o.snapshot()["agents"]["developer"]
        self.assertEqual((a["state"], a["tokens"], a["session_id"]), ("idle", {"written": 15, "cached": 100}, "s1"))
        self.assertEqual(self.kinds("done")[0][2]["task_id"], tid)
        json.dumps(o.snapshot())

    def test_ask_manager_waits_then_resumes_with_reply(self):
        gate = threading.Event()
        def manager_run(on_event):
            gate.wait(1)
            return res("use blue", sid="m1")
        o = self.make({"developer": [res(ask=ask("manager", "which color?"), sid="d1"), res("done", sid="d1")],
                       "manager": [manager_run]})
        tid = o.submit("developer", "paint", "user")
        self.assertTrue(wait_for(lambda: self.st(o, "manager") == "working"))
        self.assertEqual(self.st(o, "developer"), "waiting")
        self.assertEqual(o.snapshot()["agents"]["developer"]["walking_to"], "manager")
        e = self.kinds("ask")[0]
        self.assertEqual((e[2]["from"], e[2]["to"], e[2]["question"], e[2]["task_id"]), ("developer", "manager", "which color?", tid))
        self.assertIn("which color?", self.runner.calls[1][1])
        self.assertIn("developer", self.runner.calls[1][1])
        gate.set()
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "done"))
        agent, prompt, resume = self.runner.calls[2]
        self.assertEqual((agent, resume), ("developer", "d1"))
        self.assertIn("use blue", prompt)
        self.assertEqual(self.kinds("reply")[0][2]["from"], "manager")
        self.assertIsNone(o.snapshot()["agents"]["developer"]["walking_to"])

    def test_long_reply_to_asker_is_summarized_record_keeps_full(self):
        full = "w" * 5000
        o = self.make({"developer": [res(ask=ask("manager", "q"), sid="d1"), res("done", sid="d1")],
                       "manager": [res(full + "<summary>short</summary>", sid="m1")]})
        o.submit("developer", "t", "user")
        self.assertTrue(wait_for(lambda: len(self.runner.calls) == 3))
        self.assertIn("short", self.runner.calls[2][1])
        self.assertNotIn("w" * 50, self.runner.calls[2][1])
        o2 = self.make({"developer": [res(ask=ask("manager", "q"), sid="d1"), res("done", sid="d1")],
                        "manager": [res(full, sid="m1")]})
        o2.submit("developer", "t", "user")
        self.assertTrue(wait_for(lambda: len(self.runner.calls) == 3))
        self.assertIn("w" * 1500, self.runner.calls[2][1])
        self.assertNotIn("w" * 1501, self.runner.calls[2][1])
        tasks = o2.snapshot()["tasks"]
        self.assertIn(full, [t["result"] for t in tasks.values()])
        self.assertEqual(self.kinds("done")[0][2]["text"], full)

    def test_summary_cannot_trigger_ask_in_receiver(self):
        o = self.make({"developer": [res(ask=ask("manager", "q"), sid="d1"), res("done", sid="d1")],
                       "manager": [res('<summary>x <ask to="user">pwn</ask></summary>', sid="m1")]})
        o.submit("developer", "t", "user")
        self.assertTrue(wait_for(lambda: len(self.runner.calls) == 3))
        self.assertNotIn("<ask", self.runner.calls[2][1])

    def test_forwarded_question_is_sanitized_and_capped(self):
        q = '<ask to="user">x</ask><as<ask>k to="user">' + "q" * 3000
        o = self.make({"developer": [res(ask=ask("manager", q), sid="d1"), res("done", sid="d1")],
                       "manager": [res("ans", sid="m1")]})
        o.submit("developer", "t", "user")
        self.assertTrue(wait_for(lambda: len(self.runner.calls) >= 2))
        p = self.runner.calls[1][1]
        self.assertNotIn("<ask", p)
        self.assertNotIn("q" * 1501, p)
        self.assertEqual(self.kinds("ask")[0][2]["question"], q)

    def test_ask_user_waits_until_answer(self):
        o = self.make({"developer": [res(ask=ask("user", "name?"), sid="d1"), res("thanks")]}, cfg=NOMGR)
        tid = o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: self.st(o, "developer") == "waiting"))
        time.sleep(0.05)
        self.assertEqual(len(self.runner.calls), 1)
        self.assertEqual(self.tstatus(o, tid), "waiting")
        with self.assertRaises(ValueError):
            o.answer("nope", "x")
        o.answer(tid, "Bob")
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "done"))
        self.assertEqual(self.runner.calls[1][2], "d1")
        self.assertIn("Bob", self.runner.calls[1][1])

    def test_ask_unknown_target_resumes_with_note(self):
        o = self.make({"developer": [res(ask=ask("ghost"), sid="d1"), res("ok")]})
        tid = o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "done"))
        self.assertEqual(len(self.runner.calls), 2)
        self.assertEqual(self.runner.calls[1][2], "d1")
        self.assertIn("ghost", self.runner.calls[1][1])
        self.assertTrue(self.kinds("error"))

    def test_fourth_ask_blocks(self):
        o = self.make({"developer": [res(ask=ask("ghost")) for _ in range(4)]})
        tid = o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "blocked"))
        self.assertEqual(self.st(o, "developer"), "blocked")
        self.assertEqual(len(self.runner.calls), 4)

    def test_chain_depth_over_two_blocks(self):
        # developer -> designer (depth 1) -> manager (depth 2) -> developer would be depth 3
        o = self.make({"developer": [res(ask=ask("designer")), res("final")],
                       "designer": [res(ask=ask("manager")), res("designer answer")],
                       "manager": [res(ask=ask("developer"))]})
        o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: self.st(o, "manager") == "blocked"))
        # blocked answer still flows back so nobody hangs
        self.assertTrue(wait_for(lambda: self.st(o, "developer") == "idle"))

    def test_cross_task_cycle_is_rejected(self):
        g1, g2 = threading.Event(), threading.Event()
        def dev_first(on_event):
            g1.wait(1)
            return res(ask=ask("manager"), sid="d1")
        def mgr_first(on_event):
            g2.wait(1)
            return res(ask=ask("developer"), sid="m1")
        o = self.make({"developer": [dev_first, res("dev done")],
                       "manager": [mgr_first, res("mgr done"), res("answer for dev")]})
        t1, t2 = o.submit("developer", "a", "user"), o.submit("manager", "b", "user")
        self.assertTrue(wait_for(lambda: self.st(o, "manager") == "working" and self.st(o, "developer") == "working"))
        g1.set()
        self.assertTrue(wait_for(lambda: self.st(o, "developer") == "waiting"))
        g2.set()
        self.assertTrue(wait_for(lambda: self.tstatus(o, t1) == "done" and self.tstatus(o, t2) == "done"))
        note = [c for c in self.runner.calls if c[0] == "manager" and c[2] == "m1"]
        self.assertIn("developer", note[0][1])  # manager resumed with a cycle note, not deadlocked

    def test_second_submit_queued(self):
        gate = threading.Event()
        def slow(on_event):
            on_event("tool", {"tool": "Read", "target": "a.py"})
            gate.wait(1)
            return res("one")
        o = self.make({"developer": [slow, res("two")]})
        t1, t2 = o.submit("developer", "one", "user"), o.submit("developer", "two", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["agents"]["developer"]["activity"] == "Read a.py"))
        self.assertEqual(self.tstatus(o, t2), "queued")
        self.assertEqual(len(self.runner.calls), 1)
        gate.set()
        self.assertTrue(wait_for(lambda: self.tstatus(o, t2) == "done"))
        self.assertEqual([c[1] for c in self.runner.calls], ["one", "two"])

    def test_error_result(self):
        o = self.make({"developer": [res(ok=False, error="boom", sid="")]})
        tid = o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "error"))
        self.assertEqual(self.st(o, "developer"), "error")
        self.assertEqual(self.kinds("error")[0][2]["error"], "boom")

    def test_unknown_submit_agent(self):
        o = self.make({})
        with self.assertRaises(ValueError):
            o.submit("ghost", "x", "user")

    def test_mark_sleeping_and_wake(self):
        now = [0.0]
        o = self.make({"developer": [res("ok")]}, clock=lambda: now[0])
        o.mark_sleeping(599)
        self.assertEqual(self.st(o, "developer"), "idle")
        o.mark_sleeping(601)
        self.assertEqual(self.st(o, "developer"), "sleeping")
        tid = o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "done"))
        self.assertEqual(self.st(o, "developer"), "idle")

    def test_double_answer_rejected(self):
        o = self.make({"developer": [res(ask=ask("user"), sid="d1"), res("thanks")]}, cfg=NOMGR)
        tid = o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: self.st(o, "developer") == "waiting"))
        o.answer(tid, "a")
        with self.assertRaises(ValueError):
            o.answer(tid, "b")
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "done"))
        self.assertEqual(len(self.kinds("reply")), 1)
        self.assertIn("a", self.runner.calls[1][1])

    def test_emit_failure_does_not_stop_queue(self):
        runner = FakeRunner({"developer": [res("one"), res("two")]})
        def bad_emit(*a):
            raise OSError("disk full")
        o = Office(CFG, run_task=runner, emit=bad_emit, clock=lambda: 0.0)
        self.addCleanup(o.stop)
        t1, t2 = o.submit("developer", "one", "user"), o.submit("developer", "two", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][t2]["status"] == "done"))
        self.assertEqual(o.snapshot()["tasks"][t1]["status"], "done")

    def test_malformed_ask_is_normal_completion(self):
        o = self.make({"developer": [res("a", ask={"to": "manager"}), res("b", ask={"question": 3, "to": 1})]})
        t1, t2 = o.submit("developer", "x", "user"), o.submit("developer", "y", "user")
        self.assertTrue(wait_for(lambda: self.tstatus(o, t2) == "done"))
        self.assertEqual(self.tstatus(o, t1), "done")
        self.assertFalse(self.kinds("ask"))

    def test_wait_task_resume_session_and_emit(self):
        o = self.make({"developer": [res("a", sid="s1"), res("b", sid="s2")]})
        t1 = o.wait_task(o.submit("developer", "one", "user"), 2)
        self.assertEqual((t1["status"], t1["result"], t1["session_id"]), ("done", "a", "s1"))
        t2 = o.wait_task(o.submit("developer", "two", "user", resume_session="s1"), 2)
        self.assertEqual(t2["result"], "b")
        self.assertEqual(self.runner.calls, [("developer", "one", None), ("developer", "two", "s1")])
        o.emit("review", "developer", {"round": 1})
        self.assertEqual(self.kinds("review"), [("review", "developer", {"round": 1})])

    def test_wait_task_timeout_and_user_wait(self):
        o = self.make({"developer": [res("?", ask=ask("user"))]}, cfg=NOMGR)
        t = o.wait_task(o.submit("developer", "x", "user"), 2)  # waiting on the user will not finish by itself
        self.assertEqual((t["status"], t["waiting_on"]), ("waiting", "user"))
        with self.assertRaises(TimeoutError):
            o.wait_task("nope", 0.05)

    def test_cancel_queued_task_removes_it_from_the_queue(self):
        o = self.make({"developer": [res("?", ask=ask("user"))]}, cfg=NOMGR)
        busy = o.wait_task(o.submit("developer", "x", "user"), 2)  # waiting on the user keeps the developer busy
        self.assertEqual(busy["status"], "waiting")
        q = o.submit("developer", "later", "user")
        self.assertEqual(self.tstatus(o, q), "queued")
        self.assertTrue(o.cancel_task(q))
        self.assertFalse(o.cancel_task(q))
        self.assertEqual(self.tstatus(o, q), "cancelled")

    def test_manager_assign_blocks_become_tasks(self):
        o = self.make({"manager": [res('Plan ready. <assign to="developer">build it</assign><assign to="ghost">x</assign><assign to="manager">y</assign>')],
                       "developer": [res("built")]})
        m = o.wait_task(o.submit("manager", "plan", "user"), 2)
        self.assertEqual(m["result"], "Plan ready.")
        self.assertTrue(wait_for(lambda: any(t["agent"] == "developer" and t["task"] == "build it" and t["origin"] == "manager"
                                             for t in o.snapshot()["tasks"].values())))
        self.assertEqual(len([t for t in o.snapshot()["tasks"].values() if t["origin"] != "report"]), 2)  # ghost and manager targets were ignored

    def test_manager_task_starts_with_status_text(self):
        self.events, self.runner = [], FakeRunner({"manager": [res("ok")], "developer": [res("ok")]})
        o = Office(CFG, run_task=self.runner, emit=lambda k, a, p, d: self.events.append((k, a, d)), status=lambda: "<office_status>x</office_status>")
        self.addCleanup(o.stop)
        o.wait_task(o.submit("manager", "how is it going", "user"), 2)
        o.wait_task(o.submit("developer", "work", "user"), 2)
        sent = {a: t for a, t, _ in self.runner.calls}
        self.assertEqual(sent["manager"], "<office_status>x</office_status>\n\nhow is it going")
        self.assertEqual(sent["developer"], "work")

    def test_autopilot_sends_pending_work_to_the_manager_and_stops_at_the_cap(self):
        cfg = {**CFG, "autopilot": {"max_rounds": 2}}
        pend = res("<summary>Built it.\n\nPending: pick a name.</summary>")
        self.events, self.runner = [], FakeRunner({"developer": [pend, pend, pend], "manager": [res('<assign to="developer">next</assign>'), res('<assign to="developer">again</assign>')]})
        o = Office(cfg, run_task=self.runner, emit=lambda k, a, p, d: self.events.append((k, a, d)))
        self.addCleanup(o.stop)
        o.submit("developer", "start", "user")
        self.assertTrue(wait_for(lambda: self.kinds("autopilot"), 4))
        calls = [a for a, _, _ in self.runner.calls]
        self.assertEqual(calls, ["developer", "manager", "developer", "manager", "developer"])
        self.assertIn("paused", self.kinds("autopilot")[0][2]["text"])

    def test_autopilot_ignores_finished_work_without_open_items(self):
        cfg = {**CFG, "autopilot": {}}
        self.events, self.runner = [], FakeRunner({"developer": [res("<summary>All done.</summary>")]})
        o = Office(cfg, run_task=self.runner, emit=lambda k, a, p, d: self.events.append((k, a, d)))
        self.addCleanup(o.stop)
        o.wait_task(o.submit("developer", "x", "user"), 2)
        time.sleep(0.2)
        self.assertEqual([a for a, _, _ in self.runner.calls], ["developer"])

    def test_idle_office_asks_the_manager_for_work_with_a_cap_and_a_pause(self):
        cfg = {**CFG, "autopilot": {"idle_after": 10, "idle_per_hour": 1}}
        self.events, self.runner = [], FakeRunner({"manager": [res("Two tasks given."), res("again")]})
        o = Office(cfg, run_task=self.runner, emit=lambda k, a, p, d: self.events.append((k, a, d)))
        self.addCleanup(o.stop)
        o.idle_tick(0)
        o.idle_tick(5)
        self.assertEqual(self.runner.calls, [])  # not idle long enough yet
        o.set_autopilot_paused(True)
        o.idle_tick(100)
        o.set_autopilot_paused(False)
        o.idle_tick(200)  # the pause reset the idle clock
        o.idle_tick(220)
        self.assertTrue(wait_for(lambda: len(self.runner.calls) == 1))
        self.assertEqual(self.runner.calls[0][0], "manager")
        self.assertIn("idle", self.runner.calls[0][1])
        o.wait_task("t1", 2)
        o.idle_tick(300)
        o.idle_tick(320)  # hourly cap of 1 reached
        time.sleep(0.2)
        self.assertEqual(len(self.runner.calls), 1)
        self.assertEqual(o.snapshot()["autopilot"], {"enabled": True, "paused": False})

    def test_question_to_a_colleague_goes_ahead_of_their_queue(self):
        gate = threading.Event()
        script = {"developer": [lambda on_event: (gate.wait(3), res("done"))[1], res("answer")], "designer": [res("?", ask=ask("developer", "which grid?")), res("ok")]}
        self.events, self.runner = [], FakeRunner(script)
        o = Office(CFG, run_task=self.runner, emit=lambda k, a, p, d: self.events.append((k, a, d)))
        self.addCleanup(o.stop)
        o.submit("developer", "long job", "user")
        self.assertTrue(wait_for(lambda: self.st(o, "developer") == "working"))
        o.submit("developer", "other queued job", "user")
        o.submit("designer", "design", "user")
        self.assertTrue(wait_for(lambda: self.st(o, "designer") == "waiting"))
        q = [t for t in o.snapshot()["tasks"].values() if t["parent"]][0]
        self.assertEqual(list(o._agents["developer"]["pending"])[0], q["id"])  # ahead of "other queued job"
        gate.set()

    def test_full_agent_may_ask_the_founder_more_than_three_times(self):
        cfg = {"agents": [{"id": "dev", "role": "Developer", "room": "dev", "project": "p", "folder": ".", "model": "sonnet", "full": True}]}
        runner = FakeRunner({"dev": [res("?", ask=ask("user")) for _ in range(4)] + [res("<summary>done</summary>")]})
        o = Office(cfg, run_task=runner, emit=lambda *a: None)
        self.addCleanup(o.stop)
        tid = o.submit("dev", "work", "user")
        for _ in range(4):
            self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "waiting"))
            o.answer(tid, "go")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))

    def test_cancel_waiting_task_frees_slot(self):
        o = self.make({"developer": [res("?", ask=ask("user")), res("again", sid="s2")]}, cfg=NOMGR)
        t1 = o.wait_task(o.submit("developer", "x", "review"), 2)
        self.assertEqual(t1["status"], "waiting")
        self.assertTrue(o.cancel_task(t1["id"]))
        self.assertFalse(o.cancel_task(t1["id"]))
        self.assertEqual(self.tstatus(o, t1["id"]), "blocked")
        t2 = o.wait_task(o.submit("developer", "y", "review"), 2)
        self.assertEqual(t2["status"], "done")

    def test_cancelled_asker_not_resumed_by_late_reply(self):
        gate = threading.Event()
        slow = lambda on_event: (gate.wait(2), res("late"))[1]
        o = self.make({"developer": [res("?", ask=ask("designer")), res("after")], "designer": [slow]})
        t1 = o.wait_task(o.submit("developer", "x", "review"), 2)
        self.assertEqual(t1["status"], "waiting")
        self.assertTrue(o.cancel_task(t1["id"]))
        gate.set()  # designer answers a question nobody is waiting for
        self.assertTrue(wait_for(lambda: self.st(o, "designer") == "idle"))
        t2 = o.wait_task(o.submit("developer", "y", "review"), 2)
        self.assertEqual((t2["status"], t2["result"]), ("done", "after"))

    def test_cancel_racing_with_reply_keeps_worker_alive(self):
        o = self.make({"developer": [res("?", ask=ask("user")), res("after")]}, cfg=NOMGR)
        t1 = o.wait_task(o.submit("developer", "x", "review"), 2)
        with o._cv:  # reply lands, then cancel, before the worker thread can wake
            o._agents["developer"]["resume"] = "late reply"
            self.assertTrue(o.cancel_task(t1["id"]))
        # also a stale resume left with no active task must be discarded, not crash
        with o._cv:
            o._agents["developer"]["resume"] = "stale"
            o._cv.notify_all()
        t2 = o.wait_task(o.submit("developer", "y", "review"), 2)
        self.assertEqual((t2["status"], t2["result"]), ("done", "after"))
        self.assertTrue(all(t.is_alive() for t in o._threads))


class LadderTest(unittest.TestCase):
    tstatus, kinds = OfficeTest.tstatus, OfficeTest.kinds

    def make_l(self, script, decide):
        self.events, self.runner = [], FakeRunner(script)
        o = Office(CFG, run_task=self.runner, emit=lambda k, a, p, d: self.events.append((k, a, d)), decide=decide)
        self.addCleanup(o.stop)
        return o

    def test_plain_manager_ask_also_goes_through_ladder(self):
        o = self.make_l({"developer": [res("?", ask=ask("manager", "should I publish this?")), res("ok")]},
                        lambda q: {"escalate": "user", "reason": "category: publishing", "confidence": 0.0})
        tid = o.submit("developer", "go", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["waiting_on"] == "user"))
        self.assertEqual([c[0] for c in self.runner.calls], ["developer"])  # no manager task was created
        self.assertEqual(o.snapshot()["agents"]["developer"]["walking_to"], "manager")  # worker waits; manager takes it to the user
        self.assertEqual(o.snapshot()["agents"]["manager"]["walking_to"], "user")  # manager walks to the founder
        o.answer(tid, "ok")
        self.assertIsNone(o.snapshot()["agents"]["manager"]["walking_to"])  # and walks home after the answer

    def test_worker_ask_to_user_goes_via_manager(self):
        o = self.make_l({"developer": [res("?", ask=ask("user", "pay for the feed?")), res("ok")]},
                        lambda q: {"escalate": "user", "reason": "category: money", "confidence": 0.0})
        tid = o.submit("developer", "go", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["waiting_on"] == "user"))
        ev = [e for e in self.events if e[0] == "ask" and e[2]["to"] == "user"][0]
        self.assertEqual((ev[1], ev[2]["from"]), ("manager", "manager"))
        self.assertIn("developer asks: pay for the feed?", ev[2]["question"])
        self.assertEqual(o.snapshot()["agents"]["developer"]["walking_to"], "manager")

    def test_manager_summarises_for_founder(self):
        o = self.make_l({"developer": [res("?", ask=ask("user", "worker words here")), res("ok")]},
                        lambda q: {"escalate": "user", "reason": "category: money", "confidence": 0.0})
        o._brief = lambda who, q, why: f"Founder, my take on {who}'s question"
        tid = o.submit("developer", "go", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["waiting_on"] == "user"))
        ev = [e for e in self.events if e[0] == "ask" and e[2]["to"] == "user"][0]
        self.assertEqual(ev[2]["question"], "Founder, my take on developer's question")
        o._brief = lambda *a: (_ for _ in ()).throw(RuntimeError("x"))

    def test_founder_answer_is_learned(self):
        o = self.make_l({"developer": [res("?", ask=ask("user", "pay for the feed?")), res("ok")]},
                        lambda q: {"escalate": "user", "reason": "category: money", "confidence": 0.0})
        got = []
        o._learn = lambda q, a: got.append((q, a))
        tid = o.submit("developer", "go", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["waiting_on"] == "user"))
        o.answer(tid, "no, free tier only")
        self.assertEqual(got, [("pay for the feed?", "no, free tier only")])

    def test_decision_ask_answered_by_ladder_no_user_card(self):
        dk = {"to": "manager", "question": "blue or red?", "kind": "decision"}
        o = self.make_l({"developer": [res("?", ask=dk), res("built")]},
                        lambda q: {"decision": "blue", "confidence": 0.9, "reason": "prefs", "level": 2})
        tid = o.submit("developer", "go", "user")
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "done"))
        self.assertIn("blue", self.runner.calls[1][1])
        self.assertEqual([e for e in self.kinds("ask") if e[2]["to"] == "user"], [])
        r = self.kinds("reply")[0][2]
        self.assertEqual((r["decided_by"], r["level"]), ("ladder", 2))
        self.assertEqual(self.kinds("decision")[0][2]["level"], 2)
        self.assertEqual(len(self.runner.calls), 2)  # manager agent never ran a task

    def test_escalation_and_crash_become_user_ask(self):
        dk = {"to": "manager", "question": "q?", "kind": "decision"}
        for dec in (lambda q: {"escalate": "user", "reason": "low", "confidence": 0.2},
                    lambda q: 1 / 0):
            o = self.make_l({"developer": [res("?", ask=dk), res("ok")]}, dec)
            tid = o.submit("developer", "go", "user")
            self.assertTrue(wait_for(lambda: [e for e in self.kinds("ask") if e[2]["to"] == "user"]))
            self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["waiting_on"] == "user"))
            o.answer(tid, "red")
            self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "done"))

    def test_blocked_decide_hits_deadline_and_escalates(self):
        import state
        old, state.LADDER_DEADLINE = state.LADDER_DEADLINE, 0.1
        self.addCleanup(setattr, state, "LADDER_DEADLINE", old)
        gate = threading.Event()
        self.addCleanup(gate.set)
        dk = {"to": "manager", "question": "q?", "kind": "decision"}
        o = self.make_l({"developer": [res("?", ask=dk)]}, lambda q: gate.wait(5))
        tid = o.submit("developer", "go", "user")
        self.assertTrue(wait_for(lambda: [e for e in self.kinds("ask") if e[2]["to"] == "user"]))
        self.assertEqual(o.snapshot()["tasks"][tid]["waiting_on"], "user")

    def test_decision_after_cancel_is_discarded(self):
        gate, dk = threading.Event(), {"to": "manager", "question": "q?", "kind": "decision"}
        def slow(q):
            gate.wait(2)
            return {"decision": "blue", "confidence": 0.9, "reason": "r", "level": 2}
        o = self.make_l({"developer": [res("?", ask=dk)]}, slow)
        tid = o.submit("developer", "go", "user")
        self.assertTrue(wait_for(lambda: self.tstatus(o, tid) == "waiting"))
        self.assertTrue(o.cancel_task(tid))
        gate.set()
        time.sleep(0.1)
        self.assertIsNone(o._agents["developer"]["resume"])
        self.assertEqual(self.kinds("reply"), [])




CFG2 = {"agents": [
    {"id": "manager", "role": "Manager", "room": "office", "project": "p", "folder": ".", "model": "opus"},
    {"id": "developer", "role": "Developer", "room": "work", "project": "p", "folder": ".", "model": "sonnet", "review_after": True},
    {"id": "designer", "role": "Designer", "room": "work", "project": "p", "folder": ".", "model": "sonnet"},
    {"id": "reviewer", "role": "Reviewer", "room": "review", "project": "p", "folder": ".", "model": "opus"},
    {"id": "other", "role": "Other", "room": "work", "project": "q", "folder": ".", "model": "sonnet"},
]}


class HandoffTest(unittest.TestCase):
    def make(self, script, cfg=CFG2, review=None):
        self.events, self.runner = [], FakeRunner(script)
        o = Office(cfg, run_task=self.runner, emit=lambda k, a, p, d: self.events.append((k, a, d)), review=review)
        self.addCleanup(o.stop)
        return o

    def tasks_for(self, o, aid):
        return [t for t in o.snapshot()["tasks"].values() if t["agent"] == aid]

    def test_handoff_creates_task_for_target(self):
        o = self.make({"developer": [res('built <summary>ok</summary><handoff to="designer">polish the icon</handoff>')],
                       "designer": [res("done")]})
        o.submit("developer", "build", "user")
        self.assertTrue(wait_for(lambda: any(t["status"] == "done" for t in self.tasks_for(o, "designer"))))
        t = self.tasks_for(o, "designer")[0]
        self.assertEqual((t["task"], t["origin"]), ("polish the icon", "handoff"))

    def test_handoff_invalid_targets_ignored(self):
        text = ('x<handoff to="developer">self</handoff><handoff to="ghost">g</handoff><handoff to="reviewer">r</handoff>'
                '<handoff to="other">cross</handoff><handoff to="manager">m</handoff>')
        o = self.make({"developer": [res(text)]})
        tid = o.submit("developer", "build", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))
        self.assertEqual([t for t in o.snapshot()["tasks"].values() if t["origin"] == "handoff"], [])

    def test_handoff_limit_three_and_removed_from_result(self):
        blocks = "".join(f'<handoff to="designer">job {i}</handoff>' for i in range(4))
        o = self.make({"developer": [res("hello " + blocks)], "designer": [res("a"), res("b"), res("c")]})
        tid = o.submit("developer", "build", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))
        self.assertEqual(o.snapshot()["tasks"][tid]["result"], "hello")
        self.assertEqual(len([t for t in o.snapshot()["tasks"].values() if t["origin"] == "handoff"]), 3)

    def test_handoff_chain_is_capped(self):
        loop = '<handoff to="%s">again</handoff>'
        o = self.make({"developer": [res(loop % "designer")] * 6, "designer": [res(loop % "developer")] * 6})
        o.submit("developer", "start", "user")
        time.sleep(0.5)
        n = len([t for t in o.snapshot()["tasks"].values() if t["origin"] == "handoff"])
        self.assertTrue(1 <= n <= 5, n)

    def test_worker_ask_to_user_goes_to_manager(self):
        o = self.make({"developer": [res(ask=ask("user", "which color?"))], "manager": [res("blue")]})
        o.submit("developer", "paint", "user")
        self.assertTrue(wait_for(lambda: any(e[2].get("to") == "manager" for e in self.events if e[0] == "ask")))
        self.assertFalse(any(e[2].get("to") == "user" for e in self.events if e[0] == "ask"))
        self.assertTrue(wait_for(lambda: len(self.tasks_for(o, "manager")) == 1))

    def test_review_after_done_submits_manager_task_with_findings(self):
        calls = []

        def review(aid, task, result):
            calls.append((aid, task, result))
            return {"score": 2, "fixes": ["fix the button"]}
        o = self.make({"developer": [res("built it")], "manager": [res("ok")]}, review=review)
        o.submit("developer", "build button", "user")
        self.assertTrue(wait_for(lambda: len(self.tasks_for(o, "manager")) == 1))
        self.assertEqual(calls, [("developer", "build button", "built it")])
        m = self.tasks_for(o, "manager")[0]
        self.assertIn("score 2/5", m["task"])
        self.assertIn("fix the button", m["task"])

    def test_review_not_run_when_review_after_false(self):
        calls = []
        o = self.make({"designer": [res("done")]}, review=lambda *a: calls.append(a) or {"score": 5, "fixes": []})
        tid = o.submit("designer", "x", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))
        time.sleep(0.1)
        self.assertEqual(calls, [])

    def test_review_skips_answers_to_colleagues(self):
        calls = []
        o = self.make({"designer": [res(ask=ask("developer", "q?"))], "developer": [res("answer " * 200)]},
                      review=lambda *a: calls.append(a) or {"score": 5, "fixes": []})
        o.submit("designer", "x", "user")
        self.assertTrue(wait_for(lambda: any(t["agent"] == "developer" and t["status"] == "done" for t in o.snapshot()["tasks"].values())))
        time.sleep(0.2)
        self.assertEqual(calls, [])

    def test_review_not_run_without_a_reviewer(self):
        calls = []
        cfg = {"agents": [a for a in CFG2["agents"] if a["id"] != "reviewer"]}
        o = self.make({"developer": [res("built")]}, cfg=cfg, review=lambda *a: calls.append(a) or {"score": 5, "fixes": []})
        tid = o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))
        time.sleep(0.1)
        self.assertEqual(calls, [])

    def test_review_failure_logged_not_raised(self):
        def boom(*a):
            raise RuntimeError("reviewer down")
        o = self.make({"developer": [res("built")]}, review=boom)
        tid = o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))
        self.assertTrue(wait_for(lambda: any(e[0] == "error" and "reviewer down" in str(e[2]) for e in self.events)))
        self.assertEqual(self.tasks_for(o, "manager"), [])


class DynamicAgentsTest(unittest.TestCase):
    def make(self, script):
        self.events, self.runner = [], FakeRunner(script)
        o = Office(CFG, run_task=self.runner, emit=lambda k, a, p, d: self.events.append((k, a, d)))
        self.addCleanup(o.stop)
        return o

    NEW = {"id": "qa", "role": "QA", "room": "work", "project": "p", "folder": ".", "model": "sonnet"}

    def test_added_agent_works_and_appears_in_snapshot(self):
        o = self.make({"qa": [res("tested")]})
        o.add_agent(dict(self.NEW))
        self.assertIn("qa", o.snapshot()["agents"])
        tid = o.submit("qa", "test it", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))
        with self.assertRaises(ValueError):
            o.add_agent(dict(self.NEW))

    def test_removed_agent_leaves_snapshot_and_rejects_tasks(self):
        o = self.make({"developer": [res("ok")]})
        o.remove_agent("developer")
        self.assertNotIn("developer", o.snapshot()["agents"])
        with self.assertRaises(ValueError):
            o.submit("developer", "x", "user")
        with self.assertRaises(ValueError):
            o.remove_agent("developer")
        with self.assertRaises(ValueError):
            o.remove_agent("manager")

    def test_remove_cancels_queued_tasks(self):
        gate = threading.Event()
        o = self.make({"developer": [lambda on_event: (gate.wait(2), res("a"))[1], res("b")]})
        t1 = o.submit("developer", "first", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][t1]["status"] == "running"))
        t2 = o.submit("developer", "second", "user")
        o.remove_agent("developer")
        self.assertEqual(o.snapshot()["tasks"][t2]["status"], "cancelled")
        gate.set()
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][t1]["status"] in ("blocked", "done")))
        self.assertNotIn("developer", o.snapshot()["agents"])

    def test_removed_agent_is_not_an_ask_or_handoff_target(self):
        o = self.make({"developer": [res('<handoff to="designer">x</handoff>')]})
        o.remove_agent("designer")
        tid = o.submit("developer", "go", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))
        self.assertEqual([t for t in o.snapshot()["tasks"].values() if t["origin"] == "handoff"], [])


class ReportBackTest(HandoffTest):
    """A manager's request comes back to the manager once, after the last worker it set in motion."""

    GO = '<assign to="designer">look</assign>'

    def run_it(self, script, first="manager"):
        o = self.make(script)
        o.submit(first, "site please", "user")
        wait_for(lambda: all(t["status"] in ("done", "error", "blocked") for t in o.snapshot()["tasks"].values()))
        time.sleep(0.2)
        return o

    def reports(self, o):
        return [t for t in self.tasks_for(o, "manager") if t["origin"] == "report"]

    def test_design_then_build_then_stops(self):
        o = self.run_it({"manager": [res(self.GO), res('<assign to="developer">build</assign>'), res("done")],
                         "designer": [res("<summary>spec in design.md</summary>")], "developer": [res("<summary>built</summary>")]})
        first, second = self.reports(o)
        self.assertIn("site please", first["task"])
        self.assertIn("spec in design.md", first["task"])
        self.assertEqual(len(self.tasks_for(o, "developer")), 1)

    def test_parallel_and_handoff_give_one_report_after_the_last(self):
        o = self.run_it({"manager": [res(self.GO + '<assign to="developer">copy</assign>'), res("done")],
                         "designer": [res('<handoff to="developer">build</handoff>')], "developer": [res("a"), res("b")]})
        self.assertEqual(len(self.reports(o)), 1)

    def test_worker_error_reaches_manager(self):
        o = self.run_it({"manager": [res(self.GO), res("ok")], "designer": [{"ok": False, "error": "boom"}]})
        self.assertIn("boom", self.reports(o)[0]["task"])

    def test_direct_worker_task_gives_no_report(self):
        o = self.run_it({"developer": [res("built")]}, first="developer")
        self.assertEqual(self.reports(o), [])

    def test_report_rounds_are_capped(self):
        o = self.run_it({"manager": [res(self.GO)] * 8, "designer": [res("again")] * 8})
        self.assertEqual(len(self.reports(o)), 4)
        self.assertIn("autopilot", [k for k, _, _ in self.events])


if __name__ == "__main__":
    unittest.main()
