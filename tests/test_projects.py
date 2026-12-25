import json, os, tempfile, unittest
from unittest import mock
import config, manager, router, runner, server
from state import Office
from tests.test_server import ServerTest as _Base
from tests.test_state import FakeRunner, res, ask, wait_for

PROJ = [{"id": "ws", "name": "Project A"}, {"id": "jc", "name": "Project B"}, {"id": "empty", "name": "Empty"}]
AG = [{"id": "manager", "role": "Manager", "room": "office", "project": "ws"},
      {"id": "developer", "role": "Developer", "room": "dev", "project": "ws"},
      {"id": "reviewer", "role": "R", "room": "review", "project": "ws", "allowed_tools": []},
      {"id": "editor", "role": "Video Editor", "room": "dev", "project": "jc"}]
CFG = {"projects": PROJ[:2] + [PROJ[2]], "agents": AG}


class ResolveTest(unittest.TestCase):
    def test_resolve(self):
        self.assertEqual(config.resolve_project(CFG), "ws")  # default: first staffed
        self.assertEqual(config.resolve_project(CFG, "jc"), "jc")
        for bad in ("empty", "nope"):
            with self.assertRaises(ValueError):
                config.resolve_project(CFG, bad)
        self.assertIsNone(config.resolve_project({"agents": AG}))  # no projects configured: no filtering

    def test_empty_project_message(self):
        with self.assertRaisesRegex(ValueError, "Empty has no agents yet"):
            config.resolve_project(CFG, "empty")

    def test_load_config_rejects_dup_and_unknown_project(self):
        for agents in ([{"id": "a", "project": "ws"}, {"id": "a", "project": "jc"}], [{"id": "a", "project": "zz"}]):
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "c.json")
                json.dump({"projects": PROJ, "agents": agents}, open(p, "w"))
                with self.assertRaises(ValueError):
                    config.load_config(p)

    def test_mcp_config_validated(self):
        ok = {"command": "node", "args": [], "tools": ["a_b"]}
        bad = [dict(id="a", project="ws", room="review", mcp={"r": ok}), dict(id="a", project="ws", mcp={"r": {"command": "n"}}),
               dict(id="a", project="ws", mcp={"r": dict(ok, tools=["a b"])})]
        for a in bad:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "c.json")
                json.dump({"projects": PROJ, "agents": [a]}, open(p, "w"))
                with self.assertRaises(ValueError):
                    config.load_config(p)



class ScopeTest(unittest.TestCase):
    def test_rosters_are_project_only(self):
        self.assertEqual([a["id"] for a in manager._agents(CFG, "ws")], ["developer"])
        self.assertEqual([a["id"] for a in manager._agents(CFG, "jc")], ["editor"])
        self.assertIn("editor", manager.system_prompt(CFG, "jc"))
        self.assertNotIn("developer", manager.system_prompt(CFG, "jc"))
        self.assertNotIn("editor", router.system_prompt(CFG, "ws"))

    def test_plan_and_route_reject_other_project(self):
        with self.assertRaises(ValueError):
            manager.validate_plan({"reply": "r", "assignments": [{"agent": "editor", "task": "t"}]}, CFG, "ws")
        with self.assertRaises(ValueError):
            router.route("x", CFG, lambda s, u: '{"route": "editor"}', "ws")
        self.assertEqual(router.route("x", CFG, lambda s, u: '{"route": "editor"}', "jc"), "editor")

    def test_submit_plan_submits_nothing_cross_project(self):
        class O:
            def submit(self, *a, **k):
                raise AssertionError("must not submit")
        plan = {"reply": "r", "assignments": [{"agent": "editor", "task": "t"}]}
        self.assertEqual(manager.submit_plan(O(), plan, CFG, "ws"), [])

    def test_reviewer_scope_is_project_dir(self):
        rev = {"id": "reviewer", "model": "opus", "room": "review", "project": "ws", "folder": "/o/agents/ws/reviewer",
               "root": "/o", "allowed_tools": ["Read"]}
        c = runner.build_command(rev, "claude", None)
        self.assertIn(f"Read({runner.folder_rule('/o/agents/ws')})", c[c.index("--allowedTools") + 1].split(","))
        self.assertTrue(any(d.endswith("/o/data/**)") for d in c[c.index("--disallowedTools") + 1].split(",")))


class AskTest(unittest.TestCase):
    def test_ask_other_project_is_unknown(self):
        events, rn = [], FakeRunner({"developer": [res(ask=ask("editor"), sid="d1"), res("ok")], "editor": []})
        o = Office({"agents": AG}, run_task=rn, emit=lambda k, a, p, d: events.append((k, a, d)), clock=lambda: 0.0)
        self.addCleanup(o.stop)
        tid = o.submit("developer", "x", "user")
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))
        self.assertEqual(len(rn.calls), 2)  # editor never ran
        self.assertNotIn("editor", rn.calls[1][1].split("Valid ask targets:")[1])
        self.assertTrue([e for e in events if e[0] == "error" and "unknown agent: editor" in e[2]["error"]])


class ServerProjectTest(_Base):
    locals().update({n: None for n in dir(_Base) if n.startswith("test_")})  # do not re-run inherited cases

    def setUp(self):
        super().setUp()
        self.srv.config = CFG
        self.prompts = []

    def auto(self, **kw):
        def fake_call(config, **k):
            def call(system, user):
                self.prompts.append(system)
                return '{"route": "editor"}' if "editor" in system else '{"route": "developer"}'
            return call
        with mock.patch.object(server.manager, "make_claude_call", fake_call):
            return self.req("POST", "/api/task", {"agent": "auto", "task": "x", **kw})

    def test_auto_default_and_explicit_project(self):
        self.assertEqual(self.auto()[0], 200)
        self.assertEqual(self.office.submitted[-1][0], "developer")
        self.assertEqual(self.auto(project="jc")[0], 200)
        self.assertEqual(self.office.submitted[-1][0], "editor")
        self.assertNotIn("developer", self.prompts[-1])

    def test_auto_bad_or_empty_project_400(self):
        for p in ("empty", "nope"):
            s, b = self.auto(project=p)
            self.assertEqual(s, 400)
        self.assertIn("has no agents yet", json.loads(self.auto(project="empty")[1])["error"])
        self.assertEqual(self.auto(project=5)[0], 400)
        self.assertEqual(self.office.submitted, [])

    def test_direct_agent_project_mismatch_400(self):
        self.assertEqual(self.req("POST", "/api/task", {"agent": "editor", "task": "x", "project": "ws"})[0], 400)
        self.assertEqual(self.req("POST", "/api/task", {"agent": "editor", "task": "x", "project": "jc"})[0], 200)

    def test_review_across_projects_400(self):
        self.srv.config = {"projects": PROJ, "agents": AG}
        s, b = self.req("POST", "/api/task", {"agent": "editor", "task": "x", "review": True})
        self.assertEqual(s, 400)
        self.assertIn("same project", json.loads(b)["error"])


del _Base  # keep unittest from collecting the imported base class twice
