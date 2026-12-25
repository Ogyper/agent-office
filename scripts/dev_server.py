"""Dev server with a fake agent runner (no claude, no tokens): python scripts/dev_server.py [--port 8810]"""
import argparse, os, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=8810)
args = ap.parse_args()
os.environ["AGENT_OFFICE_DIR"] = tempfile.mkdtemp(prefix="agent-office-dev-")

import hub, runtime  # noqa: E402


def fake_run(agent, task, resume, on_event):
    time.sleep(2.5)
    if agent["id"] == "manager" and "?" in task:
        return {"session_id": "s", "final_text": "", "ask": {"to": "user", "question": "Which color should the button be?"}, "usage": {}, "ok": True}
    return {"session_id": "s", "final_text": f"{agent['name']} finished: {task[:60]}", "ask": None, "usage": {}, "ok": True}


reg = runtime.Registry(os.environ["AGENT_OFFICE_DIR"], run_task=fake_run)
print(f"dev office on http://127.0.0.1:{args.port}/  (offices in {os.environ['AGENT_OFFICE_DIR']})", flush=True)
hub.HubServer(("127.0.0.1", args.port), reg).serve_forever()
