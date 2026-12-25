import time

PROJECT = "demo"  # the demo plays in the first project's office


def play(emit, sleep=time.sleep):
    """Scripted ~25s sequence using the same event kinds Office emits. No model calls."""
    steps = [
        (1, "state", "developer", {"state": "working", "task_id": "demo1"}),
        (3, "tool", "developer", {"task_id": "demo1", "tool": "Read", "target": "index.html", "tokens": {"written": 420, "cached": 1800}}),
        (3, "tool", "developer", {"task_id": "demo1", "tool": "Edit", "target": "style.css", "tokens": {"written": 910, "cached": 2600}}),
        (3, "ask", "developer", {"from": "developer", "to": "user", "question": "Dark or light theme for the landing page?", "task_id": "demo1"}),
        (1, "state", "developer", {"state": "waiting", "task_id": "demo1"}),
        (4, "reply", "developer", {"from": "user", "to": "developer", "task_id": "demo1", "text": "Dark, please."}),
        (1, "state", "developer", {"state": "working", "task_id": "demo1"}),
        (3, "tool", "developer", {"task_id": "demo1", "tool": "Write", "target": "theme.css", "tokens": {"written": 1500, "cached": 3100}}),
        (3, "ask", "developer", {"from": "developer", "to": "manager", "question": "Should the footer link to the blog?", "task_id": "demo1"}),
        (3, "reply", "manager", {"from": "manager", "to": "developer", "task_id": "demo1", "text": "Yes, link it."}),
        (3, "done", "developer", {"task_id": "demo1", "text": "Landing page restyled with a dark theme and blog link.", "tokens": {"written": 2100, "cached": 3600}}),
        (0, "state", "developer", {"state": "idle", "task_id": "demo1"}),
    ]
    for pause, kind, agent, data in steps:
        emit(kind, agent, PROJECT, dict(data))
        sleep(pause)
