import json, subprocess, unittest
import manager
from tests.test_state import CFG, FakeRunner
CFGR = {"agents": CFG["agents"] + [{"id": "reviewer", "role": "Reviewer", "room": "review"}]}
from state import Office


def P(*a, reply="hi"):
    return {"reply": reply, "assignments": [{"agent": x, "task": t} for x, t in a]}


class ValidateTest(unittest.TestCase):
    def bad(self, plan):
        with self.assertRaises(ValueError):
            manager.validate_plan(plan, CFG)

    def test_valid_cleaned(self):
        out = manager.validate_plan(P(("developer", "  do x  "), reply=" ok "), CFG)
        self.assertEqual(out, P(("developer", "do x"), reply="ok"))

    def test_zero_assignments_ok(self):
        self.assertEqual(manager.validate_plan({"reply": "r", "assignments": []}, CFG)["assignments"], [])

    def test_rejections(self):
        self.bad("nope")
        self.bad([1])
        self.bad({"assignments": []})
        self.bad({"reply": 5, "assignments": []})
        self.bad({"reply": "r", "assignments": "x"})
        self.bad(P(("ghost", "t")))
        self.bad(P(("manager", "t")))
        self.bad(P(("developer", "")))
        self.bad(P(("developer", "  \n ")))
        self.bad(P(("developer", "x" * 4001)))
        self.bad(P(*[("developer", "t")] * 6))
        self.bad({"reply": "r", "assignments": ["developer"]})
        self.bad(P((None, "t")))
        self.bad({"reply": "r", "assignments": [{"agent": ["developer"], "task": "t"}]})
        self.bad({"reply": "r", "assignments": [{"agent": {"x": 1}, "task": "t"}]})

    def test_limits_ok(self):
        manager.validate_plan(P(*[("developer", "x" * 4000)] * 5), CFG)


class PlanTest(unittest.TestCase):
    def test_fenced_json_and_prompt(self):
        seen = []

        def call(sp, user):
            seen.append((sp, user))
            return 'Sure:\n```json\n{"reply": "ok", "assignments": [{"agent": "developer", "task": "t"}]}\n```'
        out = manager.plan("build it", CFG, call)
        self.assertEqual(out["assignments"][0]["agent"], "developer")
        self.assertIn("developer", seen[0][0])
        self.assertNotIn("manager: ", seen[0][0])
        self.assertEqual(seen[0][1], "build it")

    def test_plain_json_with_braces_in_strings(self):
        out = manager.plan("x", CFG, lambda s, u: '{"reply": "a } b", "assignments": []}')
        self.assertEqual(out["reply"], "a } b")

    def test_garbage_raises(self):
        for raw in ("no json", "{bad", "[1]"):
            with self.assertRaises(ValueError):
                manager.plan("x", CFG, lambda s, u, r=raw: r)


class SubmitPlanTest(unittest.TestCase):
    def make(self):
        r = FakeRunner({"developer": [{"session_id": "s", "final_text": "ok", "ask": None, "usage": {}, "ok": True, "error": None}] * 3,
                        "designer": [], "manager": []})
        o = Office(CFG, run_task=r, emit=lambda *a: None)
        self.addCleanup(o.stop)
        return o, r

    def test_invalid_plan_submits_nothing(self):
        o, r = self.make()
        self.assertEqual(manager.submit_plan(o, P(("developer", "ok"), ("ghost", "t")), CFG), [])
        self.assertEqual(o.snapshot()["tasks"], {})
        self.assertEqual(r.calls, [])

    def test_unhashable_agent_submits_nothing(self):
        o, r = self.make()
        plan = {"reply": "r", "assignments": [{"agent": "developer", "task": "a"}, {"agent": ["developer"], "task": "b"}]}
        self.assertEqual(manager.submit_plan(o, plan, CFG), [])
        self.assertEqual(r.calls, [])

    def test_valid_plan_submits_with_origin(self):
        o, _ = self.make()
        ids = manager.submit_plan(o, P(("developer", "a"), ("developer", "b")), CFG)
        self.assertEqual(len(ids), 2)
        self.assertEqual({o.snapshot()["tasks"][i]["origin"] for i in ids}, {"manager"})


class CallTest(unittest.TestCase):
    def run_call(self, proc, path="claude"):
        got = {}

        def fake(cmd, **kw):
            got.update(cmd=cmd, kw=kw)
            return proc
        call = manager.make_claude_call(CFG | {"claude_path": path} if path else CFG, run=fake)
        return call, got

    def cp(self, out, rc=0):
        return subprocess.CompletedProcess([], rc, out, "boom")

    def test_ok_command(self):
        call, got = self.run_call(self.cp(json.dumps({"result": "TXT", "is_error": False})))
        self.assertEqual(call("SYS", "user text"), "TXT")
        c = got["cmd"]
        self.assertEqual(c[c.index("--model") + 1], "opus")
        self.assertEqual(c[c.index("--tools") + 1], "")
        self.assertEqual(c[c.index("--system-prompt") + 1], "SYS")
        for f in ("-p", "--no-session-persistence", "--strict-mcp-config"):
            self.assertIn(f, c)
        self.assertEqual(c[c.index("--effort") + 1], "high")
        self.assertEqual(c[c.index("--output-format") + 1], "json")
        self.assertNotIn("user text", c)
        self.assertEqual(got["kw"]["input"], "user text")
        self.assertNotIn("CLAUDECODE", got["kw"]["env"])

    def test_errors(self):
        for proc in (self.cp("", 1), self.cp("not json"), self.cp(json.dumps({"result": "e", "is_error": True}))):
            call, _ = self.run_call(proc)
            with self.assertRaises(RuntimeError):
                call("s", "u")

    def test_timeout_and_missing(self):
        def boom(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 1)
        with self.assertRaises(RuntimeError):
            manager.make_claude_call(CFG | {"claude_path": "c"}, run=boom)("s", "u")
        with self.assertRaises(RuntimeError):
            manager.make_claude_call(CFG, claude_path=None, run=boom, find=lambda c: None)("s", "u")

    def test_reviewer_not_in_roster_or_plans(self):
        self.assertNotIn("reviewer", manager.system_prompt(CFGR))
        with self.assertRaises(ValueError):
            manager.validate_plan(P(("reviewer", "x")), CFGR)


if __name__ == "__main__":
    unittest.main()


class SinglelineTests(unittest.TestCase):
    CFG = {"agents": [{"id": "manager", "role": "M", "model": "opus"}, {"id": "a", "role": "A", "model": "sonnet"},
                      {"id": "b", "role": "B", "model": "sonnet"}]}

    def test_prompts_single_line(self):
        import router
        self.assertNotIn("\n", manager.system_prompt(self.CFG))
        self.assertNotIn("\n", router.system_prompt(self.CFG))
        self.assertIn("a: A; b: B", manager.system_prompt(self.CFG))

    def test_no_manager_agent_is_value_error(self):
        with self.assertRaises(ValueError):
            manager.make_claude_call({"agents": [{"id": "a", "model": "x"}]})
