import json, os, re, sys, time
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import packs
import server
from server import Handler

PLACEHOLDER = (b"<!doctype html><meta charset=utf-8><title>Agent Office</title><body style=\"font:16px system-ui;max-width:40em;margin:4em auto\">"
               b"<h1>Agent Office</h1><p>The server is running. The office view is not built into this copy yet; "
               b"the JSON API is available at <code>/api/offices</code>.</p>")


class HubServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, addr, registry):
        super().__init__(addr, HubHandler)
        self.registry = registry


def make_hub(registry, host="127.0.0.1", port=8800):
    return HubServer((host, port), registry)


def _pack_summary(p):
    full = packs.load_pack(p["id"])
    return {**p, "roles": [{"id": r["id"], "title": r["title"]} for r in full["roles"] if not r.get("manager")]}


class HubHandler(Handler):
    """Office-scoped API: the same JSON and SSE routes as one office, plus office list, create, hire, fire and layout."""

    def _office(self, oid):
        try:
            return self.server.registry.get(oid)
        except KeyError:
            self._send(404, {"error": "unknown office"})
            return None
        except ValueError as e:
            self._send(400, {"error": f"office is damaged: {e}"})
            return None

    def _upload(self):
        """Raw image bytes -> <project folder>/inbox/ of the office named in ?office=. Returns the path agents can Read."""
        rt = self._office((parse_qs(urlsplit(self.path).query).get("office") or [None])[0])
        if rt is None:
            return
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            n = -1
        if not 0 < n <= server.MAX_UPLOAD:
            self.close_connection = True
            return self._send(413 if n > server.MAX_UPLOAD else 400, {"error": f"image must be 1 byte to {server.MAX_UPLOAD // 1048576} MB"})
        data = self.rfile.read(n)
        ext = server.image_ext(data)
        if not ext:
            return self._send(400, {"error": "only PNG, JPEG, GIF or WebP images"})
        inbox = os.path.join(rt.data["office"]["project_folder"], "inbox")
        os.makedirs(inbox, exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", unquote(self.headers.get("X-Filename", ""))).strip("-.")[:40] or "image"
        dest = os.path.join(inbox, f"{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(2).hex()}-{os.path.splitext(name)[0]}.{ext}")
        with open(dest, "wb") as f:
            f.write(data)
        self._send(200, {"path": dest})

    def do_GET(self):
        if not self._guard():
            return
        sp = urlsplit(self.path)
        path, q = unquote(sp.path), parse_qs(sp.query)
        try:
            if path == "/api/offices":
                return self._send(200, self.server.registry.list())
            if path == "/api/packs":
                return self._send(200, [_pack_summary(p) for p in packs.list_packs()])
            if path in ("/api/state", "/api/events"):
                rt = self._office((q.get("office") or [None])[0])
                if rt is None:
                    return
                if path == "/api/state":
                    return self._send(200, rt.snapshot())
                hub, self.server = self.server, rt  # the SSE loop reads subs and events_path from its server
                try:
                    return self._sse()
                finally:
                    self.server = hub
            if path.startswith("/api/"):
                return self._send(404, {"error": "not found"})
            if path == "/" and not os.path.isfile(os.path.join(server.UI, "index.html")):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(PLACEHOLDER)))
                self.end_headers()
                return self.wfile.write(PLACEHOLDER)
            self._static(path)
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:
            print(f"hub GET {path}: {e}", file=sys.stderr)
            self._send(500, {"error": f"internal error: {type(e).__name__}"})

    def do_POST(self):
        if not self._guard():
            return
        path = urlsplit(self.path).path
        if path == "/api/upload":
            return self._upload()
        body = self._body()
        if body is None:
            return
        try:
            if path == "/api/offices":
                name, pack, folder = body.get("name"), body.get("pack"), body.get("project_folder")
                if not all(isinstance(x, str) for x in (name, pack, folder)):
                    return self._send(400, {"error": "name, pack and project_folder must be strings"})
                rt = self.server.registry.create(name, pack, folder)
                return self._send(200, {"id": rt.data["office"]["id"]})
            rt = self._office(body.get("office"))
            if rt is None:
                return
            if path == "/api/task":
                agent, task = body.get("agent"), self._text(body, "task")
                if task is None:
                    return
                if not isinstance(agent, str):
                    return self._send(400, {"error": "agent must be a string"})
                return self._send(200, {"task_ids": rt.submit(agent, task)})
            if path == "/api/answer":
                text, tid = self._text(body, "text"), body.get("task_id")
                if text is None:
                    return
                if not isinstance(tid, str):
                    return self._send(400, {"error": "task_id must be a string"})
                rt.answer(tid, text)
                return self._send(200, {"ok": True})
            if path == "/api/cancel":
                tid = body.get("task_id")
                if not isinstance(tid, str):
                    return self._send(400, {"error": "task_id must be a string"})
                if not rt.cancel(tid):
                    return self._send(400, {"error": "only a task still in the queue can be cancelled"})
                return self._send(200, {"ok": True})
            if path == "/api/hire":
                role = body.get("role")
                if not isinstance(role, str):
                    return self._send(400, {"error": "role must be a string"})
                col, row = body.get("col"), body.get("row")
                if (col is None) != (row is None) or any(v is not None and (not isinstance(v, int) or isinstance(v, bool)) for v in (col, row)):
                    return self._send(400, {"error": "col and row must be integers"})
                return self._send(200, {"agent": rt.hire(role, None if col is None else (col, row))})
            if path == "/api/fire":
                agent = body.get("agent")
                if not isinstance(agent, str):
                    return self._send(400, {"error": "agent must be a string"})
                rt.fire(agent)
                return self._send(200, {"ok": True})
            if path == "/api/layout":
                rooms, decor = body.get("rooms"), body.get("decor", [])
                if not isinstance(rooms, list) or not isinstance(decor, list):
                    return self._send(400, {"error": "rooms and decor must be lists"})
                rt.save_layout(rooms, decor)
                return self._send(200, {"ok": True})
            self._send(404, {"error": "not found"})
        except (BrokenPipeError, ConnectionError):
            pass
        except ValueError as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            print(f"hub POST {path}: {e}", file=sys.stderr)
            self._send(500, {"error": f"internal error: {type(e).__name__}"})
