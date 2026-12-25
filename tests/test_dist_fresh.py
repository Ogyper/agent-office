import os, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DistFreshTest(unittest.TestCase):
    def test_dist_is_built_and_newer_than_ui_sources(self):
        index = os.path.join(ROOT, "dist", "index.html")
        self.assertTrue(os.path.isfile(index), "run `npm run build` in ui/")
        built = os.path.getmtime(index)
        stale = []
        for base, _, files in os.walk(os.path.join(ROOT, "ui", "src")):
            stale += [f for f in files if os.path.getmtime(os.path.join(base, f)) > built + 1]
        self.assertEqual(stale, [], "ui/src changed after the last build: run `npm run build` in ui/")
