import http.client, json, os, tempfile, threading, time, unittest
import events, hub, runtime


def res(text="ok", ask=None, sid="s"):
    return {"session_id": sid, "final_text": text, "ask": ask, "usage": {}, "ok": True, "error": None}


class Fake:
    """run_task stand-in: per-agent scripted results, default 'ok'."""
    def __init__(self, script=None):
        self.script, self.calls = {k: list(v) for k, v in (script or {}).items()}, []

    def __call__(self, agent, task, resume, on_event):
        self.calls.append((agent["id"], task))
        q = self.script.get(agent["id"])
        return q.pop(0) if q else res("ok")


def wait_for(pred, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.proj = os.path.join(self.tmp.name, "proj")
        os.makedirs(self.proj)
        self.fake = Fake()
        self.reg = runtime.Registry(os.path.join(self.tmp.name, "offices"), run_task=self.fake)
        self.addCleanup(self.reg.stop)


class RuntimeTest(Base):
    def test_two_offices_have_separate_events_and_agents(self):
        a = self.reg.create("Alpha", "software", self.proj)
        b = self.reg.create("Beta", "video", self.proj)
        a.hire("developer")
        tid = a.submit("developer", "build")[0]
        self.assertTrue(wait_for(lambda: a.snapshot()["tasks"][tid]["status"] == "done"))
        self.assertIn("developer", a.snapshot()["agents"])
        self.assertNotIn("developer", b.snapshot()["agents"])
        self.assertTrue(any(e["kind"] == "done" for e in a.log.read(50)))
        self.assertFalse(any(e["kind"] == "done" for e in b.log.read(50)))
        self.assertNotEqual(a.log.path, b.log.path)

    def test_hire_adds_a_working_agent_live(self):
        o = self.reg.create("Alpha", "software", self.proj)
        agent = o.hire("designer")
        self.assertEqual(agent["id"], "designer")
        tid = o.submit("designer", "sketch")[0]
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))
        self.assertEqual(len(o.snapshot()["layout"]["rooms"]), 3)  # founder, manager, new hire

    def test_fire_stops_agent_and_removes_it_from_snapshot(self):
        o = self.reg.create("Alpha", "software", self.proj)
        o.hire("developer")
        o.fire("developer")
        self.assertNotIn("developer", o.snapshot()["agents"])
        self.assertNotIn("developer", [a["id"] for a in o.snapshot()["layout"]["agents"]])
        with self.assertRaises(ValueError):
            o.submit("developer", "x")
        with self.assertRaises(ValueError):
            o.fire("manager")

    def test_auto_goes_to_manager_and_unknown_agent_rejected(self):
        o = self.reg.create("Alpha", "software", self.proj)
        tid = o.submit("auto", "plan the week")[0]
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["agent"] == "manager"))
        with self.assertRaises(ValueError):
            o.submit("ghost", "x")

    def test_manager_gets_status_block_with_team(self):
        o = self.reg.create("Alpha", "software", self.proj)
        o.hire("developer")
        o.submit("manager", "how are we doing?")
        self.assertTrue(wait_for(lambda: self.fake.calls))
        self.assertIn("<office_status>", self.fake.calls[0][1])
        self.assertIn("developer", self.fake.calls[0][1])

    def test_layout_save_persists_and_validates(self):
        o = self.reg.create("Alpha", "software", self.proj)
        rooms = [dict(r) for r in o.snapshot()["layout"]["rooms"]]
        rooms[0].update(col=2, row=1)
        o.save_layout(rooms, [{"id": "d1", "kind": "plant", "room": rooms[0]["id"], "x": 0.5, "z": 0.5, "rot": 0}])
        again = runtime.Registry(os.path.join(self.tmp.name, "offices"), run_task=self.fake).get("alpha")
        self.addCleanup(again.stop)
        self.assertEqual((again.snapshot()["layout"]["rooms"][0]["col"], again.snapshot()["layout"]["decor"][0]["kind"]), (2, "plant"))
        with self.assertRaises(ValueError):
            o.save_layout([{"id": "x", "kind": "nope", "col": 0, "row": 0}], [])
        self.assertEqual(o.snapshot()["layout"]["rooms"][0]["col"], 2)  # a rejected layout changes nothing

    def test_registry_lists_and_rejects_bad_ids(self):
        self.reg.create("Alpha", "software", self.proj)
        self.assertEqual([x["id"] for x in self.reg.list()], ["alpha"])
        for bad in ("../x", "nope", "", None):
            with self.assertRaises(KeyError):
                self.reg.get(bad)


class HubTest(Base):
    def setUp(self):
        super().setUp()
        self.srv = hub.make_hub(self.reg, port=0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Content-Type": "application/json", **(headers or {})}
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data

    def make(self, name="Alpha", pack="software"):
        s, b = self.req("POST", "/api/offices", {"name": name, "pack": pack, "project_folder": self.proj})
        self.assertEqual(s, 200, b)
        return b["id"]

    def test_create_office_via_api_and_list(self):
        oid = self.make()
        s, b = self.req("GET", "/api/offices")
        self.assertEqual((s, [x["id"] for x in b]), (200, [oid]))
        s, b = self.req("GET", f"/api/state?office={oid}")
        self.assertEqual(s, 200)
        self.assertEqual(list(b["agents"]), ["manager"])
        self.assertEqual(b["layout"]["office"]["name"], "Alpha")

    def test_create_office_rejects_bad_input(self):
        for body in ({"name": "x", "pack": "software", "project_folder": os.path.join(self.tmp.name, "nope")},
                     {"name": "", "pack": "software", "project_folder": self.proj},
                     {"name": "x", "pack": "../x", "project_folder": self.proj}, {"name": 5}):
            self.assertEqual(self.req("POST", "/api/offices", body)[0], 400, body)

    def test_unknown_office_404(self):
        self.assertEqual(self.req("GET", "/api/state?office=ghost")[0], 404)
        self.assertEqual(self.req("GET", "/api/state")[0], 404)
        self.assertEqual(self.req("POST", "/api/task", {"office": "ghost", "agent": "auto", "task": "x"})[0], 404)

    def test_packs_endpoint_lists_roles(self):
        s, b = self.req("GET", "/api/packs")
        sw = next(p for p in b if p["id"] == "software")
        self.assertIn("developer", [r["id"] for r in sw["roles"]])
        self.assertNotIn("manager", [r["id"] for r in sw["roles"]])

    def test_task_hire_fire_cancel_answer_flow(self):
        oid = self.make()
        s, b = self.req("POST", "/api/hire", {"office": oid, "role": "developer"})
        self.assertEqual((s, b["agent"]["id"]), (200, "developer"))
        self.assertEqual(self.req("POST", "/api/hire", {"office": oid, "role": "astronaut"})[0], 400)
        s, b = self.req("POST", "/api/task", {"office": oid, "agent": "developer", "task": "build it"})
        self.assertEqual(s, 200)
        tid = b["task_ids"][0]
        self.assertTrue(wait_for(lambda: self.req("GET", f"/api/state?office={oid}")[1]["tasks"][tid]["status"] == "done"))
        self.assertEqual(self.req("POST", "/api/task", {"office": oid, "agent": "ghost", "task": "x"})[0], 400)
        self.assertEqual(self.req("POST", "/api/task", {"office": oid, "agent": "auto", "task": " "})[0], 400)
        self.assertEqual(self.req("POST", "/api/cancel", {"office": oid, "task_id": tid})[0], 400)
        self.assertEqual(self.req("POST", "/api/answer", {"office": oid, "task_id": tid, "text": "yes"})[0], 400)
        self.assertEqual(self.req("POST", "/api/fire", {"office": oid, "agent": "manager"})[0], 400)
        self.assertEqual(self.req("POST", "/api/fire", {"office": oid, "agent": "developer"})[0], 200)
        self.assertNotIn("developer", self.req("GET", f"/api/state?office={oid}")[1]["agents"])

    def test_layout_endpoint(self):
        oid = self.make()
        rooms = self.req("GET", f"/api/state?office={oid}")[1]["layout"]["rooms"]
        rooms[0]["col"] = 3
        self.assertEqual(self.req("POST", "/api/layout", {"office": oid, "rooms": rooms, "decor": []})[0], 200)
        rooms[0]["kind"] = "bogus"
        self.assertEqual(self.req("POST", "/api/layout", {"office": oid, "rooms": rooms, "decor": []})[0], 400)

    def test_origin_guard_applies(self):
        self.assertEqual(self.req("GET", "/api/offices", headers={"Origin": "https://evil.com"})[0], 403)
        self.assertEqual(self.req("POST", "/api/offices", {"name": "x"}, {"Origin": "https://evil.com"})[0], 403)

    def sse_events(self, oid, want, timeout=4.0):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        c.request("GET", f"/api/events?office={oid}")
        r = c.getresponse()
        out, end = [], time.time() + timeout
        try:
            while len(out) < want and time.time() < end:
                try:
                    line = r.fp.readline().decode()
                except TimeoutError:
                    break  # nothing more to replay
                if line.startswith("data: "):
                    out.append(json.loads(line[6:]))
        finally:
            c.close()
        return out

    def test_sse_replay_is_per_office(self):
        a, b = self.make("Alpha"), self.make("Beta")
        self.req("POST", "/api/hire", {"office": a, "role": "developer"})
        ev_a = self.sse_events(a, 1)
        self.assertTrue(ev_a and all(e["project"] == a for e in ev_a))
        self.assertEqual(self.sse_events(b, 1, timeout=1.0), [])


class FixPassTest(Base):
    def test_rehire_after_fire_works_and_office_stays_consistent(self):  # I1
        o = self.reg.create("Alpha", "software", self.proj)
        o.hire("developer")
        o.fire("developer")
        a = o.hire("developer")
        self.assertIn(a["id"], o.snapshot()["agents"])
        self.assertEqual(sorted(x["id"] for x in o.snapshot()["layout"]["agents"]), sorted(o.snapshot()["agents"]))
        tid = o.submit(a["id"], "go")[0]
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "done"))

    def test_fire_terminates_running_process(self):  # I2
        o = self.reg.create("Alpha", "software", self.proj)
        o.hire("developer")

        class P:
            killed = False

            def poll(self):
                return None

            def terminate(self):
                P.killed = True
        o.office._cfg["developer"]["_proc"] = P()
        o.fire("developer")
        self.assertTrue(P.killed)

    def test_corrupt_office_json_is_a_clear_error(self):  # I3
        o = self.reg.create("Alpha", "software", self.proj)
        path = os.path.join(o.dir, "office.json")
        good = json.load(open(path, encoding="utf-8"))
        for mutate in (lambda d: d["office"].pop("name"), lambda d: d["agents"][0].pop("role"), lambda d: d.update(agents=[1]),
                       lambda d: d["rooms"].append(5), lambda d: d["office"].update(project_folder=3)):
            d = json.loads(json.dumps(good))
            mutate(d)
            json.dump(d, open(path, "w", encoding="utf-8"))
            reg = runtime.Registry(self.reg.dir, run_task=self.fake)
            self.assertEqual([x["id"] for x in reg.list()], [])  # a damaged office is skipped, never a 500
            with self.assertRaises(ValueError):
                reg.get("alpha")
        d = json.loads(json.dumps(good))
        d.pop("decor")
        json.dump(d, open(path, "w", encoding="utf-8"))
        self.assertEqual(runtime.Registry(self.reg.dir, run_task=self.fake).get("alpha").snapshot()["layout"]["decor"], [])

    def test_cmd_shim_only_does_not_break_the_office(self):  # I4
        import runner
        old = runner.find_claude
        runner.find_claude = lambda cfg, **k: (_ for _ in ()).throw(RuntimeError("only a .cmd shim"))
        self.addCleanup(setattr, runner, "find_claude", old)
        reg = runtime.Registry(os.path.join(self.tmp.name, "o2"))
        self.addCleanup(reg.stop)
        o = reg.create("Beta", "software", self.proj)
        tid = o.submit("manager", "hi")[0]
        self.assertTrue(wait_for(lambda: o.snapshot()["tasks"][tid]["status"] == "error"))
        self.assertIn("shim", o.snapshot()["tasks"][tid]["result"])

    def test_hub_damaged_office_is_400_and_bad_pack_is_400(self):
        o = self.reg.create("Alpha", "software", self.proj)
        d = json.load(open(os.path.join(o.dir, "office.json"), encoding="utf-8"))
        d["office"].pop("name")
        json.dump(d, open(os.path.join(o.dir, "office.json"), "w", encoding="utf-8"))
        reg = runtime.Registry(self.reg.dir, run_task=self.fake)
        srv = hub.make_hub(reg, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
        c.request("GET", "/api/state?office=alpha")
        self.assertEqual(c.getresponse().status, 400)
        c.close()
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
        body = json.dumps({"name": "x", "pack": "nope", "project_folder": self.proj})
        c.request("POST", "/api/offices", body, {"Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 400)


class SlotApiTest(HubTest):
    def test_hire_with_cell_and_bad_cell(self):
        oid = self.make()
        s, b = self.req("POST", "/api/hire", {"office": oid, "role": "developer", "col": 1, "row": 1})
        self.assertEqual(s, 200, b)
        s, b = self.req("POST", "/api/hire", {"office": oid, "role": "designer", "col": 7, "row": 7})
        self.assertEqual(s, 400)
        s, b = self.req("POST", "/api/hire", {"office": oid, "role": "designer", "col": "x", "row": 0})
        self.assertEqual(s, 400)

    def test_upload_saves_image_in_project_inbox(self):
        oid = self.make()
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("POST", f"/api/upload?office={oid}", png, {"X-Filename": "shot.png", "Content-Length": str(len(png))})
        r = c.getresponse(); body = json.loads(r.read()); c.close()
        self.assertEqual(r.status, 200, body)
        self.assertTrue(body["path"].startswith(os.path.join(self.proj, "inbox")))
        self.assertEqual(open(body["path"], "rb").read(), png)

    def test_upload_rejects_non_image_and_unknown_office(self):
        oid = self.make()
        for q, data, want in [(f"?office={oid}", b"hello world", 400), ("?office=nope", b"\x89PNG\r\n\x1a\n00", 404)]:
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            c.request("POST", "/api/upload" + q, data, {"Content-Length": str(len(data))})
            self.assertEqual(c.getresponse().status, want)
            c.close()
        self.assertFalse(os.path.exists(os.path.join(self.proj, "inbox")))


class DecorApiTest(HubTest):
    def test_decor_saved_and_bad_decor_rejected(self):
        oid = self.make()
        s, st = self.req("GET", f"/api/state?office={oid}")
        rooms = st["layout"]["rooms"]
        good = [{"id": "d1", "kind": "plant", "room": rooms[0]["id"], "x": 2, "z": 3, "rot": 0}]
        s, b = self.req("POST", "/api/layout", {"office": oid, "rooms": rooms, "decor": good})
        self.assertEqual(s, 200, b)
        s, st = self.req("GET", f"/api/state?office={oid}")
        self.assertEqual(st["layout"]["decor"], good)
        s, b = self.req("POST", "/api/layout", {"office": oid, "rooms": rooms, "decor": [{**good[0], "kind": "bomb"}]})
        self.assertEqual(s, 400)
        s, st = self.req("GET", f"/api/state?office={oid}")
        self.assertEqual(st["layout"]["decor"], good)
