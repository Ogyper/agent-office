import unittest
import demo


class DemoTest(unittest.TestCase):
    def test_play_sequence(self):
        got, slept = [], []
        demo.play(lambda k, a, p, d: got.append((k, a, d)), sleep=slept.append)
        kinds = [k for k, _, _ in got]
        for k in ("state", "tool", "ask", "reply", "done"):
            self.assertIn(k, kinds)
        asks = [d["to"] for k, _, d in got if k == "ask"]
        self.assertEqual(asks, ["user", "manager"])
        self.assertTrue(20 <= sum(slept) <= 30)
        self.assertEqual(kinds[-2], "done")
