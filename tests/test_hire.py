import json, os, tempfile, unittest
import config, hire, officemodel as om


class HireTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.offices = os.path.join(self.tmp.name, "offices")
        self.proj = os.path.join(self.tmp.name, "proj")
        os.makedirs(self.proj)

    def make(self, pack="software", name="Studio Alpha"):
        return hire.create_office(name, pack, self.proj, self.offices)

    def odir(self, office):
        return os.path.join(self.offices, office["office"]["id"])

    def test_create_office_makes_manager_and_files(self):
        o = self.make()
        self.assertEqual(o["office"]["id"], "studio-alpha")
        self.assertEqual([a["id"] for a in o["agents"]], ["manager"])
        mgr = next(r for r in o["rooms"] if r["kind"] == "manager")
        self.assertEqual((mgr["col"], mgr["row"]), (1, 0))  # the founder's room is at (0, 0)
        d = self.odir(o)
        self.assertTrue(os.path.isfile(os.path.join(d, "office.json")))
        text = open(os.path.join(d, "agents", "manager", "CLAUDE.md"), encoding="utf-8").read()
        self.assertIn(o["agents"][0]["name"], text)
        self.assertNotIn("{{", text)
        self.assertEqual(om.load_office(os.path.join(d, "office.json"))["office"]["name"], "Studio Alpha")

    def test_create_office_ids_are_unique_and_safe(self):
        a, b = self.make(name="Same"), self.make(name="Same")
        self.assertNotEqual(a["office"]["id"], b["office"]["id"])
        c = self.make(name="../../Evil Name!")
        self.assertTrue(om.ID_RE.match(c["office"]["id"]))
        self.assertTrue(os.path.realpath(self.odir(c)).startswith(os.path.realpath(self.offices)))

    def test_create_office_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            hire.create_office("x", "software", os.path.join(self.tmp.name, "nope"), self.offices)
        f = os.path.join(self.tmp.name, "file.txt")
        open(f, "w").close()
        with self.assertRaises(ValueError):
            hire.create_office("x", "software", f, self.offices)
        with self.assertRaises(ValueError):
            hire.create_office("x", "../software", self.proj, self.offices)
        with self.assertRaises(ValueError):
            hire.create_office("   ", "software", self.proj, self.offices)

    def test_hire_fills_next_cell_and_wraps_after_four(self):
        o = self.make()
        for _ in range(4):
            hire.hire(o, self.odir(o), "developer")
        cells = [(r["col"], r["row"]) for r in o["rooms"]]
        self.assertEqual(cells, [(0, 0), (1, 0), (2, 0), (3, 0), (0, 1), (1, 1)])

    def test_two_hires_get_unique_ids_and_names(self):
        o = self.make()
        a = hire.hire(o, self.odir(o), "developer")
        b = hire.hire(o, self.odir(o), "developer")
        self.assertEqual((a["id"], b["id"]), ("developer", "developer-2"))
        self.assertNotEqual(a["name"], b["name"])
        self.assertTrue(os.path.isfile(os.path.join(self.odir(o), "agents", "developer-2", "CLAUDE.md")))

    def test_hire_unknown_role_and_persists(self):
        o = self.make()
        with self.assertRaises(ValueError):
            hire.hire(o, self.odir(o), "astronaut")
        hire.hire(o, self.odir(o), "designer")
        saved = om.load_office(os.path.join(self.odir(o), "office.json"))
        self.assertIn("designer", [a["id"] for a in saved["agents"]])

    def test_roster_in_new_hire_names_colleagues(self):
        o = self.make()
        hire.hire(o, self.odir(o), "developer")
        t = open(os.path.join(self.odir(o), "agents", "developer", "CLAUDE.md"), encoding="utf-8").read()
        self.assertIn("manager", t)

    def test_fire_worker_removes_folder_and_frees_room(self):
        o = self.make()
        a = hire.hire(o, self.odir(o), "developer")
        folder = os.path.join(self.odir(o), "agents", "developer")
        hire.fire(o, self.odir(o), "developer")
        self.assertFalse(os.path.exists(folder))
        self.assertEqual([x["id"] for x in o["agents"]], ["manager"])
        room = next(r for r in o["rooms"] if r["id"] == a["room"])
        self.assertEqual((room["kind"], room.get("agent")), ("empty", None))
        b = hire.hire(o, self.odir(o), "designer")
        self.assertEqual(b["room"], a["room"])  # vacated room is reused by the next hire
        self.assertEqual(len(o["rooms"]), 3)  # founder, manager, the reused room

    def test_fire_manager_refused_and_unknown(self):
        o = self.make()
        with self.assertRaises(ValueError):
            hire.fire(o, self.odir(o), "manager")
        with self.assertRaises(ValueError):
            hire.fire(o, self.odir(o), "ghost")
        self.assertTrue(os.path.isdir(os.path.join(self.odir(o), "agents", "manager")))

    def test_engine_config_loads_with_load_config(self):
        o = self.make()
        hire.hire(o, self.odir(o), "developer")
        hire.hire(o, self.odir(o), "reviewer")
        cfg = hire.to_engine_config(o, self.odir(o))
        p = os.path.join(self.tmp.name, "engine.json")
        json.dump(cfg, open(p, "w", encoding="utf-8"))
        loaded = config.load_config(p)
        by = {a["id"]: a for a in loaded["agents"]}
        self.assertEqual(by["reviewer"]["room"], "review")
        self.assertEqual(by["manager"]["room"], "office")
        self.assertEqual(by["developer"]["extra_folders"], [os.path.normpath(self.proj)])
        self.assertEqual(by["developer"]["project"], o["office"]["id"])
        self.assertNotIn("autopilot", cfg)
        o["office"]["autopilot"] = True
        self.assertIn("autopilot", hire.to_engine_config(o, self.odir(o)))
        self.assertFalse(by["developer"]["review_after"])  # automatic review is off by default: it costs tokens
        o["office"]["auto_review"] = True
        on = {a["id"]: a for a in hire.to_engine_config(o, self.odir(o))["agents"]}
        self.assertTrue(on["developer"]["review_after"])
        self.assertFalse(on["manager"]["review_after"])
        self.assertEqual(loaded["projects"], [{"id": o["office"]["id"], "name": "Studio Alpha"}])


class RosterRefreshTest(HireTest):
    def text(self, o, aid):
        return open(os.path.join(self.odir(o), "agents", aid, "CLAUDE.md"), encoding="utf-8").read()

    def test_hire_updates_everyones_roster_and_fire_removes_it(self):
        o = self.make()
        hire.hire(o, self.odir(o), "developer")
        hire.hire(o, self.odir(o), "designer")
        self.assertIn("designer", self.text(o, "developer"))
        self.assertIn("designer", self.text(o, "manager"))
        hire.fire(o, self.odir(o), "designer")
        self.assertNotIn("designer:", self.text(o, "developer"))
        self.assertNotIn("designer:", self.text(o, "manager"))


class SameNameTest(HireTest):
    def test_same_name_gets_a_number_automatically(self):
        names = [self.make(name=n)["office"]["name"] for n in ("Studio", "Studio", "studio", "Studio")]
        self.assertEqual(names, ["Studio", "Studio 2", "studio 3", "Studio 4"])

    def test_concurrent_creates_do_not_collide(self):
        import threading
        out = []
        ts = [threading.Thread(target=lambda: out.append(self.make(name="Race")["office"]["id"])) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(set(out)), 6)


class SlotHireTest(HireTest):
    def test_new_office_has_founder_room_next_to_manager(self):
        o = self.make()
        kinds = {(r["col"], r["row"]): r["kind"] for r in o["rooms"]}
        self.assertEqual(kinds, {(0, 0): "founder", (1, 0): "manager"})
        self.assertEqual([r.get("agent") for r in o["rooms"] if r["kind"] == "founder"], [None])

    def test_hire_at_chosen_adjacent_cell(self):
        o = self.make()
        a = hire.hire(o, self.odir(o), "developer", cell=(1, 1))
        room = next(r for r in o["rooms"] if r["id"] == a["room"])
        self.assertEqual((room["col"], room["row"]), (1, 1))
        b = hire.hire(o, self.odir(o), "designer", cell=(2, 0))
        self.assertEqual(next(r for r in o["rooms"] if r["id"] == b["room"])["col"], 2)

    def test_cell_behind_or_left_of_the_building_is_refused(self):
        o = self.make()
        for cell in [(0, -1), (1, -1), (-1, 0)]:
            with self.assertRaises(ValueError):
                hire.hire(o, self.odir(o), "developer", cell=cell)

    def test_hire_at_bad_cell_is_rejected_and_changes_nothing(self):
        o = self.make()
        before = (len(o["rooms"]), len(o["agents"]))
        for cell in [(0, 0), (5, 5), (3, 0)]:
            with self.assertRaises(ValueError):
                hire.hire(o, self.odir(o), "developer", cell=cell)
        self.assertEqual((len(o["rooms"]), len(o["agents"])), before)


class FounderMigrationTest(HireTest):
    def test_old_office_without_founder_room_gets_one_next_to_the_manager(self):
        o = self.make()
        o["rooms"] = [r for r in o["rooms"] if r["kind"] != "founder"]
        hire.ensure_founder(o)
        kinds = sorted(r["kind"] for r in o["rooms"])
        self.assertEqual(kinds, ["founder", "manager"])
        f = next(r for r in o["rooms"] if r["kind"] == "founder")
        self.assertIn((f["col"], f["row"]), [(0, 0), (2, 0), (1, 1)])
        self.assertIsNone(f.get("agent"))
        hire.ensure_founder(o)  # second call changes nothing
        self.assertEqual(sum(r["kind"] == "founder" for r in o["rooms"]), 1)

    def test_runtime_opens_an_old_office_and_saves_the_founder_room(self):
        o = self.make()
        d = self.odir(o)
        o["rooms"] = [r for r in o["rooms"] if r["kind"] != "founder"]
        om.save_office(os.path.join(d, "office.json"), o)
        import runtime
        rt = runtime.OfficeRuntime(d, run_task=lambda *a: {})
        self.assertTrue(any(r["kind"] == "founder" for r in rt.snapshot()["layout"]["rooms"]))
        self.assertTrue(any(r["kind"] == "founder" for r in om.load_office(os.path.join(d, "office.json"))["rooms"]))
