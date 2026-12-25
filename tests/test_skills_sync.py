import os, tempfile, unittest
import skills_sync as ss


def mk(root, rel, name=None, body="x"):
    d = os.path.join(root, *rel.split("/"))
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "SKILL.md"), "w") as f:
        f.write(f"---\nname: {name or os.path.basename(d)}\ndescription: does {body}\n---\n{body}\n")
    return d


class SkillsTests(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.home = os.path.join(self.t.name, "home")
        c = os.path.join(self.home, ".claude")
        mk(c, "skills/mine", body="user")
        mk(c, "plugins/cache/mk/pl/1.0.0/skills/mine", body="plugin-dup")
        mk(c, "plugins/cache/mk/pl/1.0.0/skills/old", body="old")
        mk(c, "plugins/cache/mk/pl/1.2.0/skills/new", name="shiny", body="new")
        mk(c, "plugins/cache/mk/pl/1.10.0/skills/newest", body="newest")

    def test_discover_order_dedupe_newest(self):
        f = ss.discover(self.home)
        self.assertEqual(set(f), {"mine", "newest"})  # newest version only; user skill wins the duplicate
        self.assertIn(os.path.join("skills", "mine"), f["mine"])
        self.assertNotIn("cache", f["mine"])

    def test_selection_all_list_absent_review(self):
        f = ss.discover(self.home)
        self.assertEqual(set(ss.wanted({"skills": "all"}, f)[0]), set(f))
        self.assertEqual(ss.wanted({"skills": ["mine", "nope"]}, f), ({"mine": f["mine"]}, ["nope"]))
        self.assertEqual(ss.wanted({}, f), ({}, []))
        self.assertEqual(ss.wanted({"skills": ["mine"], "room": "review"}, f), ({"mine": f["mine"]}, []))

    def test_match_by_frontmatter_name(self):
        c = os.path.join(self.home, ".claude")
        mk(c, "skills/folder-x", name="pretty-name")
        sel, missing = ss.wanted({"skills": ["pretty-name"]}, ss.discover(self.home))
        self.assertEqual((list(sel), missing), (["folder-x"], []))

    def test_sync_idempotent_and_contained(self):
        folder = os.path.join(self.t.name, "agents", "dev")
        os.makedirs(folder)
        cfg = {"agents": [{"id": "dev", "folder": folder, "skills": ["mine"]},
                          {"id": "rev", "folder": os.path.join(self.t.name, "agents", "rev"), "room": "review", "skills": "all"}]}
        r = ss.sync(cfg, home=self.home)
        self.assertEqual(r["dev"]["skills"], 1)
        self.assertEqual(r["rev"]["skills"], len(ss.discover(self.home)))
        dest = os.path.join(folder, ".claude", "skills", "mine", "SKILL.md")
        self.assertTrue(os.path.exists(dest))
        m = os.stat(dest).st_mtime_ns
        self.assertEqual(ss.copy_skill(ss.discover(self.home)["mine"], os.path.join(folder, ".claude", "skills"), "mine"), 0)
        self.assertEqual(os.stat(dest).st_mtime_ns, m)

    def test_ecc_layout_ignores_mirrors(self):
        c = os.path.join(self.t.name, "h2", ".claude", "plugins", "cache", "ecc", "ecc", "2.2.3")
        mk(c, "skills/security-review", body="canon")
        mk(c, "docs/tr/skills/translated-only")
        mk(c, ".kiro/skills/mirror-only")
        mk(c, ".claude/skills/dotclaude-skill")
        mk(c, "pi/core/skills/pi-only")
        self.assertEqual(set(ss.discover(os.path.join(self.t.name, "h2"))), {"security-review", "dotclaude-skill"})

    def test_size_cap_and_symlink_skip(self):
        src = mk(self.t.name, "src/big")
        with open(os.path.join(src, "blob"), "wb") as f:
            f.write(b"0" * (ss.MAX_SKILL_BYTES + 1))
        self.assertIsNone(ss.copy_skill(src, os.path.join(self.t.name, "dst"), "big"))
        self.assertFalse(os.path.exists(os.path.join(self.t.name, "dst", "big")))


if __name__ == "__main__":
    unittest.main()
