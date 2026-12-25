import json, os, tempfile, unittest
import config, events


def write_cfg(d, agents, yasak=()):
    p = os.path.join(d, "office.config.json")
    with open(p, "w") as f:
        json.dump({"office": {"name": "o", "port": 8800}, "forbidden_folders": list(yasak),
                   "projects": [{"id": "p", "name": "P"}], "agents": agents}, f)
    return p


def agent(i, **kw):
    a = {"id": i, "role": "r", "room": "office", "project": "p", "model": "sonnet",
         "effort": "medium", "allowed_tools": []}
    a.update(kw)
    return a


class ConfigTests(unittest.TestCase):
    def test_bad_id(self):
        with tempfile.TemporaryDirectory() as d:
            for bad in ("Bad", "a b", "", "x" * 41, "ok\n"):
                with self.assertRaises(ValueError):
                    config.load_config(write_cfg(d, [agent(bad)]))

    def test_forbidden_folder(self):
        with tempfile.TemporaryDirectory() as d:
            ban = os.path.join(d, "secret")
            with self.assertRaises(ValueError):
                config.load_config(write_cfg(d, [agent("a", folder=os.path.join(ban, "x"))], [ban]))

    def test_default_folder_created(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.load_config(write_cfg(d, [agent("dev")]))
            self.assertTrue(os.path.isdir(os.path.join(d, "agents", "p", "dev")))
            self.assertEqual(cfg["agents"][0]["folder"], os.path.join(d, "agents", "p", "dev"))



class EventTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        events.EVENTS_PATH = os.path.join(self.d.name, "data", "events.jsonl")
        events._last_id = None

    def tearDown(self):
        self.d.cleanup()

    def test_append_read(self):
        a = events.append_event("tool", "dev", "p", {"x": 1})
        b = events.append_event("tool", "dev", "p", {"x": 2})
        self.assertLess(a["id"], b["id"])
        self.assertIn("ts", a)
        self.assertEqual(events.read_events(1), [b])
        self.assertEqual(events.read_events(5), [a, b])

    def test_id_continues_after_restart(self):
        a = events.append_event("k", "dev", "p", {})
        events._last_id = None
        self.assertEqual(events.append_event("k", "dev", "p", {})["id"], a["id"] + 1)

    def test_rotation_and_id_continuity(self):
        events.MAX_BYTES = 200
        self.addCleanup(setattr, events, "MAX_BYTES", 5 * 1024 * 1024)
        last = [events.append_event("k", "d", "p", {"pad": "x" * 100}) for _ in range(5)][-1]
        self.assertTrue(os.path.exists(events.EVENTS_PATH[:-6] + ".1.jsonl"))
        events._last_id = None
        self.assertEqual(events.append_event("k", "d", "p", {})["id"], last["id"] + 1)

    def test_tail_read_drops_partial_line(self):
        for i in range(50):
            events.append_event("k", "d", "p", {"i": i, "pad": "y" * 50})
        got = events.tail_lines(events.EVENTS_PATH, 500)
        self.assertLess(len(got), 50)
        import json
        self.assertTrue(all(isinstance(json.loads(l), dict) for l in got))  # no partial JSON line

    def test_lock(self):
        p = os.path.join(self.d.name, "data", "office.lock")
        events.acquire_lock(p, alive=lambda pid: True, pid=111)
        with self.assertRaises(RuntimeError):
            events.acquire_lock(p, alive=lambda pid: True, pid=222)
        events.acquire_lock(p, alive=lambda pid: False, pid=222)  # stale lock taken over
        self.assertEqual(open(p).read(), "222")
        events.release_lock(p, pid=111)  # not ours: untouched
        self.assertTrue(os.path.exists(p))
        events.release_lock(p, pid=222)
        self.assertFalse(os.path.exists(p))
        self.assertTrue(events.pid_alive(os.getpid()))

    def test_read_missing(self):
        self.assertEqual(events.read_events(3), [])


if __name__ == "__main__":
    unittest.main()


class ReadNewTests(unittest.TestCase):
    def test_tail_and_rotation_reset(self):
        import server
        with tempfile.TemporaryDirectory() as d:
            events.EVENTS_PATH = os.path.join(d, "events.jsonl")
            events._last_id = None
            for i in range(40):
                events.append_event("k", "a", "p", {"pad": "z" * 60})
            evs, off = server.read_new(0, tail=600)
            self.assertTrue(0 < len(evs) < 40)
            self.assertEqual(evs[-1]["id"], 40)
            self.assertEqual(server.read_new(off), ([], off))
            self.assertEqual(server.read_new(off + 10**6)[0][0]["id"], 1)  # offset past the end resets to 0


class ReviewerConfigTests(unittest.TestCase):
    def test_review_room_tool_guard(self):
        for tools, ok in (([], True), (["Read", "Grep"], True), (["Write"], False), (["Bash(ls:*)"], False), (["WebFetch"], False)):
            with tempfile.TemporaryDirectory() as d:
                p = write_cfg(d, [agent("reviewer", room="review", allowed_tools=tools)])
                if ok:
                    config.load_config(p)
                else:
                    with self.assertRaises(ValueError):
                        config.load_config(p)
        self.assertIn("prefix", __import__("review")._review_prompt("t", "c", "w") or "prefix")
        self.assertIn("caps the score at 2", __import__("review")._review_prompt("t", "c", "w"))
