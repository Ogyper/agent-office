import os, tempfile, unittest
import officemodel as om


def office(rooms=None, agents=None):
    return {
        "office": {"id": "o1", "name": "O", "type": "software", "project_folder": "/p", "look": "day", "quality": "high"},
        "agents": agents if agents is not None else [{"id": "manager", "name": "Mia", "role": "manager", "room": "r0", "model": "opus", "effort": "medium"}],
        "rooms": rooms if rooms is not None else [{"id": "r0", "kind": "manager", "col": 0, "row": 0, "agent": "manager"}],
        "decor": [], "pets": [],
    }


def rooms(n):
    return [{"id": f"r{i}", "kind": "empty", "col": i % 4, "row": i // 4} for i in range(n)]


class LayoutTest(unittest.TestCase):
    def test_next_free_cell_row_major_and_wraps(self):
        self.assertEqual(om.next_free_cell([]), (0, 0))
        self.assertEqual(om.next_free_cell(rooms(3)), (3, 0))
        self.assertEqual(om.next_free_cell(rooms(4)), (0, 1))

    def test_next_free_cell_fills_gap(self):
        r = rooms(4)
        del r[1]
        self.assertEqual(om.next_free_cell(r), (1, 0))

    def test_bounds(self):
        self.assertEqual(om.bounds(rooms(5)), (4, 2))
        self.assertEqual(om.bounds([]), (0, 0))

    def test_move_room_to_free_cell(self):
        r = rooms(2)
        om.move_room(r, "r0", 3, 1)
        self.assertEqual((r[0]["col"], r[0]["row"]), (3, 1))

    def test_move_room_swaps_with_occupied_cell(self):
        r = rooms(2)
        om.move_room(r, "r0", 1, 0)
        self.assertEqual([(x["col"], x["row"]) for x in r], [(1, 0), (0, 0)])

    def test_move_unknown_room(self):
        with self.assertRaises(ValueError):
            om.move_room(rooms(1), "zz", 0, 0)


class ValidateTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(om.validate_office(office())["office"]["id"], "o1")

    def test_rejects_missing_fields(self):
        for key in ("office", "agents", "rooms"):
            d = office()
            del d[key]
            with self.assertRaises(ValueError) as c:
                om.validate_office(d)
            self.assertIn(key, str(c.exception))

    def test_rejects_bad_ids(self):
        for bad in ("../x", "Up", "a" * 41, ""):
            d = office()
            d["office"]["id"] = bad
            with self.assertRaises(ValueError):
                om.validate_office(d)

    def test_rejects_bad_room_kind_and_missing_agent(self):
        d = office(rooms=[{"id": "r0", "kind": "nope", "col": 0, "row": 0}])
        with self.assertRaises(ValueError):
            om.validate_office(d)
        d = office(rooms=[{"id": "r0", "kind": "work", "col": 0, "row": 0, "agent": "ghost"}])
        with self.assertRaises(ValueError):
            om.validate_office(d)

    def test_rejects_duplicate_cells_and_bad_pet(self):
        r = rooms(2)
        r[1].update(col=0, row=0)
        with self.assertRaises(ValueError):
            om.validate_office(office(rooms=r))
        d = office()
        d["pets"] = [{"id": "p", "coat": "purple", "name": "x", "home": "r0"}]
        with self.assertRaises(ValueError):
            om.validate_office(d)


class FileTest(unittest.TestCase):
    def test_save_roundtrip_and_corrupt(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "office.json")
            om.save_office(p, office())
            self.assertEqual(om.load_office(p)["office"]["id"], "o1")
            self.assertEqual(os.listdir(d), ["office.json"])
            open(p, "w", encoding="utf-8").write("{not json")
            with self.assertRaises(ValueError):
                om.load_office(p)


class SlotsTest(unittest.TestCase):
    def test_negative_cells_and_founder_kind_are_valid(self):
        o = {"office": {"id": "o", "name": "O", "type": "software", "project_folder": "/p"}, "agents": [], "decor": [], "pets": [],
             "rooms": [{"id": "r1", "kind": "founder", "col": -1, "row": 0}, {"id": "r2", "kind": "empty", "col": 0, "row": -1}]}
        om.validate_office(o)
        o["rooms"][0]["col"] = 99
        with self.assertRaises(ValueError):
            om.validate_office(o)

    def test_open_slots_are_only_beside_and_in_front_never_behind_a_wall(self):
        rooms = [{"col": 0, "row": 0}, {"col": 1, "row": 0}]
        self.assertEqual(om.open_slots(rooms), [(2, 0), (0, 1), (1, 1)])

    def test_decor_fields_are_validated(self):
        o = {"office": {"id": "o", "name": "O", "type": "software", "project_folder": "/p"}, "agents": [], "pets": [],
             "rooms": [{"id": "r1", "kind": "work", "col": 0, "row": 0}],
             "decor": [{"id": "d1", "kind": "plant", "room": "r1", "x": 2.5, "z": 3, "rot": 0}]}
        om.validate_office(o)
        for bad in [{"kind": "bomb"}, {"room": "nope"}, {"x": "left"}, {"x": 99}, {"id": "BAD ID"}, {"rot": None}]:
            o2 = {**o, "decor": [{**o["decor"][0], **bad}]}
            with self.assertRaises(ValueError, msg=str(bad)):
                om.validate_office(o2)
