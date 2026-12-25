import http.client, json, os, tempfile, threading, time, unittest
import events, server


class FakeOffice:
    def __init__(self):
        self.submitted, self.answered, self.emitted = [], [], []

    def submit(self, agent, task, origin):
        self.submitted.append((agent, task, origin))
        return "t1"

    def emit(self, kind, agent, data):
        self.emitted.append((kind, agent, data))

    def answer(self, tid, text):
        if tid != "t1":
            raise ValueError("not waiting")
        self.answered.append((tid, text))

    def snapshot(self):
        return {"agents": {"developer": {"tokens": {"written": 5, "cached": 1}}}, "tasks": {}}


CFG = {"agents": [{"id": "manager"}, {"id": "developer"}, {"id": "reviewer", "allowed_tools": []}]}


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = events.EVENTS_PATH, events._last_id
        events.EVENTS_PATH, events._last_id = os.path.join(self.tmp, "events.jsonl"), None
        self.office = FakeOffice()
        self.srv = server.make_server(CFG, self.office, port=0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        events.EVENTS_PATH, events._last_id = self.old

    def req(self, method, path, body=None, headers=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = dict(headers or {})
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        return r.status, r.read()

    def test_open_relative_path_resolves_inside_project_only(self):
        self.assertEqual(self.req("POST", "/api/open", {"path": "nope/missing.md"})[0], 404)
        self.assertEqual(self.req("POST", "/api/open", {"path": "../../Windows/win.ini"})[0], 400)

    def test_open_only_inside_office_roots(self):
        opened = []
        old = server.reveal
        server.reveal = opened.append
        self.addCleanup(setattr, server, "reveal", old)
        inside = os.path.join(server.ROOT, "LICENSE")
        for bad in ("relative.txt", os.path.join(tempfile.gettempdir()), os.path.join(server.ROOT, "nope.txt"), 'C:\\x"y', 5):
            self.assertIn(self.req("POST", "/api/open", {"path": bad})[0], (400, 403, 404))
        self.assertEqual(self.req("POST", "/api/open", {"path": inside}, {"Origin": "https://evil.com"})[0], 403)
        self.assertEqual(opened, [])
        st = self.req("POST", "/api/open", {"path": inside})[0]
        self.assertEqual(st, 200 if os.name == "nt" else 501)
        if os.name == "nt":
            self.assertEqual(len(opened), 1)

    def test_upload_saves_images_by_content(self):
        code = os.path.join(self.tmp, "code")
        os.makedirs(code)
        cfg = {"agents": [{"id": "developer", "folder": os.path.join(self.tmp, "dev"), "extra_folders": [code]}]}
        srv = server.make_server(cfg, self.office, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

        def up(data, name="a b.png"):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
            c.request("POST", "/api/upload", body=data, headers={"X-Filename": name, "Content-Type": "image/png"})
            r = c.getresponse()
            return r.status, json.loads(r.read())

        st, j = up(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
        self.assertEqual(st, 200)
        self.assertTrue(j["path"].startswith(os.path.join(code, "inbox")) and j["path"].endswith(".png"))
        self.assertEqual(open(j["path"], "rb").read()[:4], b"\x89PNG")
        self.assertEqual(up(b"<html>not an image</html>", "evil.png")[0], 400)
        self.assertEqual(up(b"", "x.png")[0], 400)
        st, j = up(b"\xff\xd8\xff" + b"0" * 10, "../../x.jpg")
        self.assertEqual(os.path.dirname(j["path"]), os.path.join(code, "inbox"))

    def test_static_pages_cannot_be_framed_or_load_foreign_scripts(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", "/")
        r = c.getresponse()
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy") or "")
        r.read()
        c.close()

    def test_host_and_origin(self):
        self.assertEqual(self.req("GET", "/api/state")[0], 200)
        self.assertEqual(self.req("GET", "/api/state", headers={"Host": "evil.com"})[0], 403)
        self.assertEqual(self.req("GET", "/api/state", headers={"Host": "localhost.evil.com"})[0], 403)
        self.assertEqual(self.req("GET", "/api/state", headers={"Origin": "http://evil.com"})[0], 403)
        self.assertEqual(self.req("GET", "/api/state", headers={"Origin": "null"})[0], 403)
        self.assertEqual(self.req("GET", "/api/state", headers={"Origin": "http://localhost:3000"})[0], 403)  # another local app is not us
        self.assertEqual(self.req("GET", "/api/state", headers={"Origin": f"http://127.0.0.1:{self.port}"})[0], 200)
        self.assertEqual(self.req("POST", "/api/task", {"agent": "developer", "task": "x"},
                                  {"Origin": "https://evil.com"})[0], 403)

    def test_task_validation(self):
        s, b = self.req("POST", "/api/task", {"agent": "ghost", "task": "x"})
        self.assertEqual((s, "error" in json.loads(b)), (400, True))
        self.assertEqual(self.req("POST", "/api/task", {"agent": "developer", "task": "x" * 4001})[0], 400)
        self.assertEqual(self.req("POST", "/api/task", {"agent": ["a"], "task": "x"})[0], 400)
        self.assertEqual(self.office.submitted, [])
        s, b = self.req("POST", "/api/task", {"agent": "developer", "task": " hi "})
        self.assertEqual((s, json.loads(b)), (200, {"task_ids": ["t1"]}))
        self.assertEqual(self.office.submitted, [("developer", "hi", "user")])

    def test_review_flag(self):
        for bad in [{"review": "yes"}, {"review": 1}, {"agent": "auto", "review": True}, {"agent": "reviewer", "review": True},
                    {"review": True, "criteria": ""}, {"review": True, "criteria": 5}]:
            self.assertEqual(self.req("POST", "/api/task", {"agent": "developer", "task": "x", **bad})[0], 400, bad)
        self.assertEqual(self.office.submitted, [])
        for tools in (["Write"], ["Bash"], ["WebFetch"], ["Read", "Write"]):
            self.srv.config["agents"][2]["allowed_tools"] = tools
            self.assertEqual(self.req("POST", "/api/task", {"agent": "developer", "task": "x", "review": True})[0], 400, tools)
        self.srv.config["agents"][2]["allowed_tools"] = []
        calls, done = [], threading.Event()
        old = server.review.run_review_loop
        server.review.run_review_loop = lambda *a, **k: (calls.append(a[1:5]), done.set(), {"rounds": 1, "score": 5, "passed": True, "task_id": "t9"})[2]
        try:
            s, b = self.req("POST", "/api/task", {"agent": "developer", "task": "x", "review": True, "criteria": "c"})
            self.assertEqual((s, json.loads(b)["review"]), (200, "started"))
            self.assertTrue(done.wait(2))
            self.assertEqual(calls, [("developer", "reviewer", "x", "c")])
            end = time.time() + 2
            while not self.office.emitted and time.time() < end:
                time.sleep(0.01)
            self.assertEqual(self.office.emitted, [("review_done", "developer", {"producer": "developer", "reviewer": "reviewer", "rounds": 1, "score": 5, "passed": True, "task_id": "t9"})])
        finally:
            server.review.run_review_loop = old

    def test_review_crash_emits_error(self):
        errs, done = [], threading.Event()
        self.office.emit = lambda k, a, d: (errs.append((k, a, d)), done.set())
        old = server.review.run_review_loop
        server.review.run_review_loop = lambda *a, **k: 1 / 0
        try:
            self.assertEqual(self.req("POST", "/api/task", {"agent": "developer", "task": "x", "review": True})[0], 200)
            self.assertTrue(done.wait(2))
            self.assertEqual(errs[0][0], "error")
            end = time.time() + 2
            while len(errs) < 2 and time.time() < end:
                time.sleep(0.01)
            self.assertEqual((errs[1][0], errs[1][2]["passed"]), ("review_done", False))
        finally:
            server.review.run_review_loop = old

    def test_review_concurrency_cap(self):
        gate, started = threading.Event(), threading.Semaphore(0)
        old = server.review.run_review_loop
        server.review.run_review_loop = lambda *a, **k: (started.release(), gate.wait(5), {"rounds": 1, "score": 5, "passed": True, "task_id": "t"})[2]
        post = lambda: self.req("POST", "/api/task", {"agent": "developer", "task": "x", "review": True})[0]
        try:
            self.assertEqual([post(), post()], [200, 200])
            self.assertTrue(started.acquire(timeout=2) and started.acquire(timeout=2))
            self.assertEqual(post(), 429)
            gate.set()
            end = time.time() + 2
            while time.time() < end and post() == 429:
                time.sleep(0.05)
            self.assertLess(time.time(), end)  # slot released
        finally:
            gate.set()
            server.review.run_review_loop = old

    def test_body_limits(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.putrequest("POST", "/api/task")  # oversized length header, no body: avoids Windows reset races
        c.putheader("Content-Length", str(16 * 1024 + 1))
        c.endheaders()
        self.assertEqual(c.getresponse().status, 413)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.putrequest("POST", "/api/task")
        c.endheaders()
        self.assertEqual(c.getresponse().status, 400)  # missing Content-Length
        self.assertEqual(self.req("POST", "/api/task", raw="not json")[0], 400)
        self.assertEqual(self.req("POST", "/api/task", raw="[1]")[0], 400)

    def test_answer(self):
        self.assertEqual(self.req("POST", "/api/answer", {"task_id": "t1", "text": "yes"})[0], 200)
        self.assertEqual(self.req("POST", "/api/answer", {"task_id": "zz", "text": "yes"})[0], 400)
        self.assertEqual(self.office.answered, [("t1", "yes")])

    def test_tokens_state(self):
        s, b = self.req("GET", "/api/tokens")
        self.assertEqual(json.loads(b), {"developer": {"written": 5, "cached": 1}})

    def test_static_and_traversal(self):
        ui = tempfile.mkdtemp()
        with open(os.path.join(ui, "index.html"), "w", encoding="utf-8") as f:
            f.write("<html></html>")
        old_ui = server.UI
        server.UI = ui
        self.addCleanup(setattr, server, "UI", old_ui)
        s, b = self.req("GET", "/")
        self.assertEqual(s, 200)
        self.assertIn(b"<", b)
        for p in ("/../server.py", "/%2e%2e/server.py", "/..%2fserver.py", "/%2e%2e%2fconfig.py", "/..\\server.py", "/%5c..%5cserver.py", "/a%00b"):
            self.assertIn(self.req("GET", p)[0], (403, 404), p)
            self.assertNotIn(b"make_server", self.req("GET", p)[1])
        self.assertEqual(self.req("GET", "/nope.html")[0], 404)

    def _sse(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", "/api/events")
        return c, c.getresponse()

    def test_sse_replay_and_live(self):
        e = events.append_event("state", "developer", "p", {"state": "working"})
        c, r = self._sse()
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(r.fp.readline().decode()[6:])["id"], e["id"])
        r.fp.readline()
        e2 = events.append_event("done", "developer", "p", {})
        self.assertEqual(json.loads(r.fp.readline().decode()[6:])["id"], e2["id"])
        c.close()

    def test_demo_broadcast_not_persisted(self):
        c, r = self._sse()
        c2 = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c2.request("POST", "/api/demo/start")
        r2 = c2.getresponse()
        self.assertEqual((r2.status, json.loads(r2.read())), (200, {"started": True}))
        ev = json.loads(r.fp.readline().decode()[6:])
        self.assertTrue(ev["demo"])
        self.assertEqual(events.read_events(10), [])
        self.assertEqual(self.req("POST", "/api/demo/start")[1], b'{"started": false}')
        self.assertEqual(self.req("GET", "/api/demo/start")[0], 404)
        c.close()

    def test_methods(self):
        for m in ("PUT", "DELETE", "PATCH", "OPTIONS"):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            c.request(m, "/api/state")
            r = c.getresponse()
            self.assertEqual((r.status, r.getheader("Allow")), (405, "GET, POST"))

    def test_second_server_same_port_fails(self):
        with self.assertRaises(OSError):
            server.make_server(CFG, self.office, port=self.port)

    def test_sse_partial_line_and_disconnect(self):
        c, r = self._sse()
        with open(events.EVENTS_PATH, "ab") as f:  # half-written line
            f.write(b'{"id": 7, "kind": "sta')
        import time
        time.sleep(1.2)
        with open(events.EVENTS_PATH, "ab") as f:
            f.write(b'te", "agent": "a"}\n')
        ev = json.loads(r.fp.readline().decode()[6:])
        self.assertEqual(ev["id"], 7)
        self.assertEqual(len(self.srv.subs), 1)
        r.close()
        c.close()
        for _ in range(40):  # next write after close fails and unsubscribes
            self.srv.broadcast({"id": 1})
            if not self.srv.subs:
                break
            time.sleep(0.2)
        self.assertEqual(len(self.srv.subs), 0)


class OfficeStatusTest(unittest.TestCase):
    def test_status_lists_state_and_last_result(self):
        import server
        cfg = {"agents": [{"id": "manager", "role": "Manager"}, {"id": "developer", "role": "Developer"}, {"id": "designer", "role": "Designer"}]}
        evs = [{"kind": "state", "agent": "developer", "ts": 1, "data": {"state": "working"}},
               {"kind": "done", "agent": "developer", "ts": 2, "data": {"text": "<summary>Built the app.</summary>"}},
               {"kind": "state", "agent": "developer", "ts": 3, "data": {"state": "idle"}}]
        out = server.office_status(cfg, evs)
        self.assertIn("developer (Developer): idle. Last finished", out)
        self.assertIn("Built the app.", out)
        self.assertIn("designer (Designer): unknown.", out)
        self.assertNotIn("- manager", out)
