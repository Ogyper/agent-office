import json, unittest
from unittest import mock
import router
from tests.test_state import CFG
from tests import test_server
CFGR = {"agents": CFG["agents"] + [{"id": "reviewer", "role": "Reviewer", "room": "review"}]}


def R(v):
    return lambda sp, u: json.dumps({"route": v})


class RouteTest(unittest.TestCase):
    def test_valid_and_complex(self):
        self.assertEqual(router.route("x", CFG, R("developer")), "developer")
        self.assertEqual(router.route("x", CFG, lambda s, u: '```json\n{"route": "designer"}\n```'), "designer")
        self.assertIsNone(router.route("x", CFG, R("complex")))

    def test_rejections(self):
        for v in ("ghost", "manager", ["developer"], {"a": 1}, None, 5):
            with self.assertRaises(ValueError, msg=repr(v)):
                router.route("x", CFG, R(v))
        for raw in ("nope", "[1]", '{"other": "developer"}'):
            with self.assertRaises(ValueError, msg=raw):
                router.route("x", CFG, lambda s, u, raw=raw: raw)

    def test_prompt_lists_agents_not_manager(self):
        seen = []
        router.route("do it", CFG, lambda s, u: seen.append((s, u)) or '{"route": "complex"}')
        self.assertIn("developer: Developer", seen[0][0])
        self.assertNotIn("manager:", seen[0][0])
        self.assertEqual(seen[0][1], "do it")


class ServerAutoTest(test_server.ServerTest):
    # inherited base cases are disabled so they do not run twice
    locals().update({n: None for n in dir(test_server.ServerTest) if n.startswith("test_")})

    def auto(self, route, plan=None):
        n = {"plan": 0}

        def fake_plan(*a):
            n["plan"] += 1
            return {"reply": "planned", "assignments": [{"agent": "developer", "task": "t"}]}
        with mock.patch("server.router.route", route), mock.patch("server.manager.plan", plan or fake_plan),                 mock.patch("server.manager.make_claude_call", lambda c, **kw: None):
            return n, self.req("POST", "/api/task", {"agent": "auto", "task": "do x"})

    def test_routed_skips_manager(self):
        n, (s, b) = self.auto(lambda t, c, call, *p: "developer")
        self.assertEqual((s, n["plan"]), (200, 0))
        self.assertEqual(self.office.submitted, [("developer", "do x", "router")])

    def test_complex_and_any_failure_fall_back_once(self):
        def raiser(e):
            def r(t, c, call):
                raise e
            return r
        cases = [lambda t, c, call, *p: None] + [raiser(e) for e in (
            ValueError("v"), RuntimeError("r"), StopIteration(), TypeError("t"), AttributeError("a"))]
        for rt in cases:
            self.office.submitted.clear()
            n, (s, b) = self.auto(rt)
            self.assertEqual((s, n["plan"]), (200, 1))
            self.assertEqual(self.office.submitted, [("developer", "t", "manager")])

    def test_bad_router_config_falls_back(self):
        self.srv.config = dict(CFG, router=["haiku"])  # .get on a list -> AttributeError
        n, (s, b) = self.auto(lambda t, c, call, *p: "developer")
        self.assertEqual((s, n["plan"]), (200, 1))
        self.assertEqual(self.office.submitted, [("developer", "t", "manager")])

    def call_args(self, cfg):
        self.srv.config = dict(CFG, **cfg)
        seen = {}

        def factory(config, **kw):
            seen["kw"] = kw
            return lambda sp, u: seen.setdefault("user", u) and '{"route": "developer"}'
        with mock.patch("server.manager.make_claude_call", factory):
            self.req("POST", "/api/task", {"agent": "auto", "task": " do x "})
        return seen

    def test_router_call_settings(self):
        for cfg in ({}, {"router": {"model": "", "effort": None}}, {"router": {"model": "haiku", "effort": "low"}}):
            seen = self.call_args(cfg)
            self.assertEqual(seen["kw"], {"timeout": 30.0, "model": "haiku", "effort": "low"})
            self.assertEqual(seen["user"], "do x")  # server strips; router adds nothing

    def test_reviewer_not_routable(self):
        self.assertNotIn("reviewer", router.system_prompt(CFGR))
        with self.assertRaises(ValueError):
            router.route("x", CFGR, R("reviewer"))


if __name__ == "__main__":
    unittest.main()
