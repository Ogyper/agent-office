import os, unittest
import packs

ALL = ["software", "video", "design-marketing", "research", "blank"]


class PacksTest(unittest.TestCase):
    def test_all_five_packs_load_and_have_one_manager(self):
        self.assertEqual(sorted(p["id"] for p in packs.list_packs()), sorted(ALL))
        for pid in ALL:
            pack = packs.load_pack(pid)
            self.assertEqual(sum(1 for r in pack["roles"] if r.get("manager")), 1, pid)

    def test_every_role_has_a_template_file(self):
        for pid in ALL:
            for r in packs.load_pack(pid)["roles"]:
                self.assertTrue(os.path.isfile(os.path.join(packs.PACKS_DIR, pid, r["id"] + ".md")), (pid, r["id"]))

    def test_handoff_targets_exist_in_pack(self):
        for pid in ALL:
            pack = packs.load_pack(pid)
            ids = {r["id"] for r in pack["roles"]}
            for r in pack["roles"]:
                self.assertLessEqual(set(r.get("handoff_to", [])), ids, (pid, r["id"]))
                self.assertNotIn(r["id"], r.get("handoff_to", []))

    def test_role_fields(self):
        for pid in ALL:
            for r in packs.load_pack(pid)["roles"]:
                for k in ("id", "title", "names", "model", "effort", "room_theme", "look"):
                    self.assertIn(k, r, (pid, r["id"], k))
                self.assertTrue(r["names"])

    def test_render_fills_placeholders_and_rejects_unknown(self):
        ctx = {"name": "Mia", "title": "Manager", "project_folder": "/proj", "roster": "- dev", "office": "Acme"}
        text = packs.render_role("software", "manager", ctx)
        self.assertIn("Mia", text)
        self.assertNotIn("{{", text)
        pack = packs.load_pack("software")
        path = os.path.join(packs.PACKS_DIR, "software", "developer.md")
        with open(path, encoding="utf-8", newline="") as f:
            old = f.read()
        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(old + "\n{{bogus}}")
            with self.assertRaises(ValueError):
                packs.render_role("software", "developer", ctx)
        finally:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(old)

    def test_templates_teach_the_rules(self):
        ctx = {"name": "A", "title": "T", "project_folder": "/p", "roster": "", "office": "O"}
        for pid in ALL:
            for r in packs.load_pack(pid)["roles"]:
                t = packs.render_role(pid, r["id"], ctx)
                if r.get("manager"):
                    self.assertIn("<assign", t)
                else:
                    self.assertIn('<ask to="manager">', t)
                    self.assertIn("<summary>", t)

    def test_pack_id_path_traversal_rejected(self):
        for bad in ("../x", "a/b", ""):
            with self.assertRaises(ValueError):
                packs.load_pack(bad)
        with self.assertRaises(ValueError):
            packs.get_role(packs.load_pack("software"), "nope")
