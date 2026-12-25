import http.client, json, os, socket, subprocess, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class SmokeTest(unittest.TestCase):
    def call(self, port, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_start_serves_page_and_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = os.path.join(tmp, "proj")
            os.makedirs(proj)
            port = free_port()
            env = {**os.environ, "AGENT_OFFICE_DIR": os.path.join(tmp, "offices"), "PYTHONUTF8": "1"}
            p = subprocess.Popen([sys.executable, os.path.join(ROOT, "start.py"), "--no-browser", "--port", str(port)], env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
            try:
                end, ok = time.time() + 15, False
                while time.time() < end and not ok:
                    try:
                        ok = self.call(port, "GET", "/api/offices") == (200, b"[]")
                    except OSError:
                        time.sleep(0.2)
                self.assertTrue(ok, "server did not come up")
                s, body = self.call(port, "GET", "/")
                self.assertEqual(s, 200)
                self.assertIn(b"Agent Office", body)
                s, body = self.call(port, "POST", "/api/offices", {"name": "Smoke", "pack": "software", "project_folder": proj})
                self.assertEqual(s, 200, body)
                s, body = self.call(port, "GET", "/api/state?office=smoke")
                self.assertEqual(list(json.loads(body)["agents"]), ["manager"])
            finally:
                p.terminate()
                try:
                    out = p.communicate(timeout=10)[0]
                except subprocess.TimeoutExpired:
                    p.kill()
                    out = p.communicate()[0]
            self.assertIn(f"http://localhost:{port}/", out)

    def test_help_lists_flags(self):
        out = subprocess.run([sys.executable, os.path.join(ROOT, "start.py"), "--help"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0)
        self.assertIn("--no-browser", out.stdout)
