import os, tempfile, unittest
import events


class EventLogTest(unittest.TestCase):
    def test_separate_logs_have_separate_files_and_ids(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = events.EventLog(os.path.join(d, "a", "e.jsonl")), events.EventLog(os.path.join(d, "b", "e.jsonl"))
            a.append("state", "x", "p", {"n": 1})
            a.append("state", "x", "p", {"n": 2})
            b.append("done", "y", "q", {})
            self.assertEqual([e["id"] for e in a.read(10)], [1, 2])
            self.assertEqual([(e["id"], e["kind"]) for e in b.read(10)], [(1, "done")])

    def test_ids_continue_after_restart(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "e.jsonl")
            events.EventLog(p).append("state", "x", "p", {})
            self.assertEqual(events.EventLog(p).append("state", "x", "p", {})["id"], 2)
            self.assertEqual(len(events.EventLog(p).read(10)), 2)
