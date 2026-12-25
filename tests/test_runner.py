import io, json, threading, unittest
import runner

A = {"id": "developer", "model": "sonnet", "effort": "medium", "allowed_tools": ["Read", "Edit"],
     "folder": ".", "project": "p"}


class FakeProc:
    def __init__(self, lines, rc=0, err=""):
        self.stdin, self.stdout, self.stderr = io.StringIO(), io.StringIO("".join(l + "\n" for l in lines)), io.StringIO(err)
        self.rc = rc
        self.written = None

    def wait(self):
        self.written = self.stdin.getvalue() if not self.stdin.closed else self.written
        return self.rc


class FakeStdin(io.StringIO):
    def close(self):  # keep value readable after close
        self.final = self.getvalue()
        super().close()


def launcher(proc):
    calls = []
    def launch(cmd, **kw):
        calls.append((cmd, kw))
        proc.stdin = FakeStdin()
        return proc
    return launch, calls


class T(unittest.TestCase):
    def test_clean_env(self):
        e = runner.clean_env({"CLAUDECODE": "1", "CLAUDE_CODE_X": "1", "PATH": "p"})
        self.assertEqual(e, {"PATH": "p"})
        e = runner.clean_env({"CLAUDE_CODE_OAUTH_TOKEN": "t", "CLAUDE_CODE_GIT_BASH_PATH": "g", "CLAUDE_CODE_SSE_PORT": "1"})
        self.assertEqual(set(e), {"CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH"})

    def test_build_command(self):
        c = runner.build_command(A, "claude", None)
        self.assertEqual(c[0], "claude")
        for x in ("-p", "--model", "sonnet", "--output-format", "stream-json", "--verbose", "--strict-mcp-config"):
            self.assertIn(x, c)
        self.assertNotIn("--resume", c)
        self.assertEqual(c[c.index("--mcp-config") + 1], '{"mcpServers":{}}')
        allow = c[c.index("--allowedTools") + 1]
        self.assertIn("Read(/", allow)
        self.assertIn("Edit(/", allow)
        self.assertTrue(all(r.endswith("/**)") for r in allow.split(",")))
        self.assertEqual(c[c.index("--setting-sources") + 1], "project,local")
        self.assertNotIn("Skill", allow)
        deny = c[c.index("--disallowedTools") + 1]
        for d in ("Read(**/.env)", "Bash(rm:*)", "Bash(git push:*)", "Bash(curl:*)", "Bash(git reset:*)", "Bash(npx:*)", "Bash(powershell:*)"):
            self.assertIn(d, deny)
        self.assertIn('<ask to="ID">', c[c.index("--append-system-prompt") + 1])
        r = runner.build_command(A, "claude", "sess1")
        self.assertEqual(r[r.index("--resume") + 1], "sess1")

    def test_no_tools_agent_denies_all(self):
        c = runner.build_command({**A, "allowed_tools": []}, "claude", None)
        self.assertNotIn("--allowedTools", c)
        self.assertEqual(c[c.index("--tools") + 1], "")
        self.assertEqual(c[c.index("--effort") + 1], "medium")

    def test_find_claude_order(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as d:
            for v, h in (("2.1.335", "a"), ("2.1.337", "b"), ("2.1.40", "c")):
                p = os.path.join(d, "Claude-Data", "x", "claude-code", v, h)
                os.makedirs(p); open(os.path.join(p, "claude.exe"), "w").close()
            none = lambda n: None
            self.assertIn("2.1.337", runner.find_claude({}, which=none, localappdata=d))
            self.assertEqual(runner.find_claude({}, which=lambda n: "P", localappdata=d), "P")
            self.assertEqual(runner.find_claude({"claude_path": "C"}, which=lambda n: "P", localappdata=d), "C")
            self.assertIsNone(runner.find_claude({}, which=none, localappdata=os.path.join(d, "nope")))

    def test_parse_ask(self):
        self.assertIsNone(runner.parse_ask("all done"))
        self.assertIsNone(runner.parse_ask('x <ask to="developer">why'))
        self.assertEqual(runner.parse_ask('hm\n<ask to="developer">which port?</ask>'),
                         {"to": "developer", "question": "which port?"})

    def test_parse_ask_kind(self):
        self.assertEqual(runner.parse_ask('<ask to="manager" kind="decision">which?</ask>'),
                         {"to": "manager", "question": "which?", "kind": "decision"})
        self.assertEqual(runner.parse_ask('<ask to="manager" kind="weird">which?</ask>'),
                         {"to": "manager", "question": "which?"})
        self.assertIn("kind=", runner.SYSTEM_PROMPT)
        self.assertNotIn("\n", runner.SYSTEM_PROMPT)

    def test_run_ok(self):
        lines = [json.dumps({"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "name": "Read", "input": {"file_path": "a.txt"}}]}}),
                 "not json",
                 json.dumps({"type": "result", "session_id": "s9", "result": 'ok\n<ask to="manager">q?</ask>',
                             "usage": {"output_tokens": 3}, "is_error": False})]
        launch_proc = FakeProc(lines)
        launch, calls = launcher(launch_proc)
        ev = []
        r = runner.run_task(A, "SECRET TASK", None, lambda k, d: ev.append((k, d)), launch=launch, claude_path="C:/x/claude.exe")
        self.assertTrue(r["ok"]); self.assertEqual(r["session_id"], "s9")
        self.assertEqual(r["ask"], {"to": "manager", "question": "q?"})
        self.assertEqual(r["usage"], {"output_tokens": 3})
        self.assertEqual(ev, [("tool", {"tool": "Read", "target": "a.txt"})])
        self.assertNotIn("SECRET TASK", " ".join(calls[0][0]))
        self.assertEqual(launch_proc.stdin.final, "SECRET TASK")
        self.assertEqual(calls[0][1]["cwd"], ".")
        self.assertNotIn("CLAUDECODE", calls[0][1]["env"])

    def test_real_stream_sample(self):
        # Real capture from claude 2.1.337 (not-logged-in run): result event has is_error, session_id, result, usage.
        import os
        with open(os.path.join(os.path.dirname(__file__), "fixtures", "stream_sample.jsonl"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        launch, _ = launcher(FakeProc(lines, rc=1))
        r = runner.run_task(A, "t", None, lambda *a: None, launch=launch, claude_path="claude")
        self.assertFalse(r["ok"]); self.assertEqual(r["error"], "Not logged in · Please run /login")
        self.assertEqual(r["session_id"], "7493b5a0-243b-4dc2-abf7-3008ca3fd63b")
        launch, _ = launcher(FakeProc(lines, rc=0))
        r = runner.run_task(A, "t", None, lambda *a: None, launch=launch, claude_path="claude")
        self.assertFalse(r["ok"])  # is_error true even with rc 0

    def test_tools_bare_names(self):
        c = runner.build_command({**A, "allowed_tools": ["Bash(git:*)", "Bash(ls:*)", "Read"]}, "claude", None)
        self.assertEqual(c[c.index("--tools") + 1], "Bash,Read")
        self.assertEqual(c[c.index("--allowedTools") + 1], f"Bash(git:*),Bash(ls:*),Read({runner.folder_rule('.')})")

    def test_folder_rule_and_scoping(self):
        self.assertEqual(runner.folder_rule("C:/Work/Me/agents/dev"), "//c/Work/Me/agents/dev/**")
        r = runner.scoped_tools(["Write", "Glob", "Grep", "Read", "Bash(ls:*)"], "/x/a")
        self.assertEqual(r[-1], "Bash(ls:*)")
        self.assertEqual(len([t for t in r if t.startswith("Read(")]), 1)  # Glob/Grep/Read dedupe to one Read rule
        self.assertTrue(r[0].startswith("Write("))

    def test_skill_only_when_opted_in(self):
        c = runner.build_command({**A, "skills": ["x"]}, "claude", None)
        self.assertIn("Skill", c[c.index("--tools") + 1].split(","))
        self.assertIn("Skill", c[c.index("--allowedTools") + 1].split(","))
        c = runner.build_command(A, "claude", None)
        self.assertNotIn("Skill", c[c.index("--tools") + 1])

    def test_reviewer_is_read_only_and_scoped_to_root(self):
        rev = {"id": "reviewer", "model": "opus", "effort": "medium", "room": "review", "folder": "/o/agents/reviewer",
               "root": "/o", "allowed_tools": ["Read", "Glob", "Grep", "Skill"], "skills": ["security-review"]}
        c = runner.build_command(rev, "claude", None)
        self.assertEqual(c[c.index("--tools") + 1], "Read,Glob,Grep,Skill")
        allow = c[c.index("--allowedTools") + 1].split(",")
        self.assertEqual(sorted(allow), sorted([f"Read({runner.folder_rule('/o')})", "Skill"]))
        deny = c[c.index("--disallowedTools") + 1].split(",")
        for d in ("Write", "Edit", "NotebookEdit", "Bash", "WebFetch", "WebSearch", "Read(**/.env)", "Read(~/.claude/**)", "Read(**/.git/**)"):
            self.assertIn(d, deny)
        self.assertTrue(any(d.startswith("Read(") and d.endswith("/o/data/**)") for d in deny))
        self.assertEqual(c[c.index("--setting-sources") + 1], "project,local")
        self.assertEqual(c[c.index("--mcp-config") + 1], '{"mcpServers":{}}')
        p = c[c.index("--append-system-prompt") + 1]
        self.assertNotIn("\n", p)
        for w in ("[HIGH]", "caps the score at 2", "caps it at 3", "Never ask questions"):
            self.assertIn(w, p)

    def test_find_claude_skips_cmd_shim(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(runner.find_claude({}, which=lambda n: "C:/x/claude.exe", localappdata=d), "C:/x/claude.exe")
            with self.assertRaises(RuntimeError):
                runner.find_claude({}, which=lambda n: "C:/x/claude.CMD", localappdata=d)
            p = os.path.join(d, "Claude-Data", "x", "claude-code", "2.1.1", "h")
            os.makedirs(p)
            open(os.path.join(p, "claude.exe"), "w").close()
            self.assertIn("2.1.1", runner.find_claude({}, which=lambda n: "C:/x/claude.cmd", localappdata=d))

    def test_odd_blocks_and_callback_error(self):
        lines = [json.dumps({"type": "assistant", "message": {"content": [
                    "str", None, {"type": "tool_use", "name": "Read", "input": "bad"},
                    {"type": "tool_use", "name": "Edit", "input": {"path": "b"}}, {"type": "text", "text": "yo"}]}}),
                 json.dumps({"type": "result", "session_id": "s", "result": "", "usage": {}})]
        launch, _ = launcher(FakeProc(lines))
        def boom(k, d): raise RuntimeError("cb")
        r = runner.run_task(A, "t", None, boom, launch=launch, claude_path="claude")
        self.assertTrue(r["ok"]); self.assertEqual(r["final_text"], "yo")

    def test_timeout_kills(self):
        class Hang(FakeProc):
            def __init__(self):
                super().__init__([])
                self.ev = threading.Event(); self.killed = False
                self.stdout = self
            def __iter__(self): return self
            def __next__(self):
                self.ev.wait(5); raise StopIteration
            def kill(self): self.killed = True; self.ev.set()
            def wait(self): return -9
        h = Hang()
        launch, _ = launcher(h)
        r = runner.run_task(A, "t", None, lambda *a: None, launch=launch, claude_path="claude", timeout=0.1)
        self.assertTrue(h.killed); self.assertFalse(r["ok"]); self.assertEqual(r["error"], "timeout after 0.1s")

    def test_is_error_prefers_result_over_stderr(self):
        res = json.dumps({"type": "result", "session_id": "s", "result": "Not logged in", "is_error": True})
        launch, _ = launcher(FakeProc([res], rc=1, err="hook noise\n"))
        r = runner.run_task(A, "t", None, lambda *a: None, launch=launch, claude_path="claude")
        self.assertEqual(r["error"], "Not logged in")
        res = json.dumps({"type": "result", "session_id": "s", "result": "", "is_error": True})
        launch, _ = launcher(FakeProc([res], rc=1, err="hook noise\n"))
        r = runner.run_task(A, "t", None, lambda *a: None, launch=launch, claude_path="claude")
        self.assertEqual(r["error"], "hook noise")

    def test_missing_binary(self):
        orig = runner.find_claude
        runner.find_claude = lambda c: None
        try:
            r = runner.run_task(A, "t", None, lambda *a: None)
        finally:
            runner.find_claude = orig
        self.assertFalse(r["ok"]); self.assertIn("not found", r["error"])

    def test_nonzero_exit_uses_last_stderr(self):
        launch, _ = launcher(FakeProc([], rc=1, err="boom\nreal error\n"))
        r = runner.run_task(A, "t", None, lambda *a: None, launch=launch, claude_path="claude")
        self.assertFalse(r["ok"]); self.assertEqual(r["error"], "real error")

    def test_launch_oserror(self):
        def launch(cmd, **kw): raise OSError("nope")
        r = runner.run_task(A, "t", None, lambda *a: None, launch=launch, claude_path="claude")
        self.assertFalse(r["ok"]); self.assertIn("nope", r["error"])

    def test_review_room_gets_ask_free_prompt(self):
        c = runner.build_command({**A, "room": "review", "allowed_tools": []}, "claude", None)
        p = c[c.index("--append-system-prompt") + 1]
        self.assertNotIn("<ask", p.replace("Never ask questions or use <ask> blocks", ""))
        self.assertIn("Never ask", p)

    def test_extract_summary(self):
        f = runner.extract_summary
        self.assertEqual(f("work\n<summary> old </summary> more <summary>\n new one \n</summary>"), "new one")
        self.assertEqual(f("x" * 3000), "x" * 1500)
        self.assertEqual(f("abc <summary>never closed"), "abc <summary>never closed")
        self.assertEqual(f("y" * 3000 + "<summary>open"), "y" * 1500)
        self.assertEqual(len(f("<summary>" + "z" * 3000 + "</summary>")), 1500)
        self.assertEqual(f("<summary>abcdef</summary>", 3), "abc")
        self.assertEqual((f(""), f(None)), ("", ""))

    def test_extract_summary_strips_ask_tags(self):
        out = runner.extract_summary('<summary>ok <ask to="manager">leak?</ask> done</summary>')
        self.assertNotIn("<ask", out)
        self.assertIsNone(runner.parse_ask(out))
        self.assertIsNone(runner.parse_ask(runner.extract_summary('no block <ask to="user">q</ask>')))

    def test_clean_text_and_summary_edge_cases(self):
        c, f = runner.clean_text, runner.extract_summary
        self.assertNotIn("<ask", c('a <ask to="x"><ask to="y">q</ask> b', 100).lower())
        self.assertEqual(c("<as<ask>k to=\"x\">hi</ask>", 100).lower().count("<ask"), 0)
        self.assertNotIn("<ask", f('<summary><as<ask>k to="x">q</ask ></summary>').lower())
        self.assertEqual(f('<ASK to="x">a</ask >'), "a")
        self.assertEqual(c("x" * 3000, 1500), "x" * 1500)
        self.assertEqual(c("ab" + '<ask to="x', 100), "ab")
        self.assertEqual(c("a" * 5 + '<ask to="x">', 7), "aaaaa")
        self.assertEqual(f("body <summary> \n </summary>"), "body <summary> \n </summary>")
        self.assertEqual(f("é" * 2000), "é" * 1500)
        self.assertEqual(c(None, 5), "")

    def test_work_prompt_requests_summary_review_prompt_does_not(self):
        self.assertIn("<summary>", runner.SYSTEM_PROMPT)
        self.assertIn("80 words", runner.SYSTEM_PROMPT)
        self.assertNotIn("<summary>", runner.REVIEW_PROMPT)

    def test_mcp_tools_scoped_per_tool(self):
        a = dict(A, mcp={"rea": {"command": "node", "args": ["x.mjs", "mcp"], "tools": ["inspect_web_page"]}})
        c = runner.build_command(a, "claude", None)
        cfg = json.loads(c[c.index("--mcp-config") + 1])
        self.assertEqual(cfg, {"mcpServers": {"rea": {"command": "node", "args": ["x.mjs", "mcp"]}}})
        allow = c[c.index("--allowedTools") + 1].split(",")
        self.assertIn("mcp__rea__inspect_web_page", allow)
        self.assertNotIn("mcp__rea", allow)
        self.assertNotIn("mcp__rea__inspect_web_page", c[c.index("--tools") + 1])
        self.assertNotIn("Bash", c[c.index("--tools") + 1])
        b = runner.build_command(dict(a, browser=True, root="/r"), "claude", None)
        self.assertIn("Bash(python -X utf8 /r/browser_launch.py:*)", b[b.index("--allowedTools") + 1])
        self.assertEqual(b[b.index("--tools") + 1].count("Bash"), 1)
        self.assertIn("python -X utf8 /r/browser_launch.py <https URL>", b[b.index("--append-system-prompt") + 1])

    def test_extra_folders_scoped_and_added(self):
        a = dict(A, extra_folders=["/proj/code"])
        c = runner.build_command(a, "claude", None)
        allow = c[c.index("--allowedTools") + 1].split(",")
        self.assertIn("Edit(" + runner.folder_rule("/proj/code") + ")", allow)
        self.assertEqual(c[c.index("--add-dir") + 1], "/proj/code")
        self.assertNotIn("--add-dir", runner.build_command(A, "claude", None))


if __name__ == "__main__":
    unittest.main()


class AccessModeTest(unittest.TestCase):
    AG = {"id": "dev", "role": "Developer", "room": "work", "project": "p", "model": "sonnet", "effort": "medium",
          "folder": "/off/agents/dev", "root": "/off", "extra_folders": ["/proj"], "access": "restricted",
          "allowed_tools": ["Read", "Write", "Edit", "Glob", "Grep", "Skill", "WebSearch", "Bash"]}

    def cmd(self, **kw):
        return runner.build_command({**self.AG, **kw}, "claude", None)

    def test_restricted_has_no_tools_flag_and_loads_user_skills(self):
        c = self.cmd()
        self.assertNotIn("--tools", c)
        self.assertEqual(c[c.index("--setting-sources") + 1], "user,project,local")
        allow = c[c.index("--allowedTools") + 1].split(",")
        self.assertIn("Skill", allow)
        self.assertIn("Bash", allow)

    def test_restricted_denies_push_but_not_npx(self):
        deny = self.cmd()[self.cmd().index("--disallowedTools") + 1].split(",")
        for d in ("Bash(git push:*)", "Bash(rm:*)", "Bash(curl:*)", "Read(**/.env)"):
            self.assertIn(d, deny)
        for ok in ("Bash(npx:*)", "Bash(pip install:*)"):
            self.assertNotIn(ok, deny)

    def test_file_tools_scoped_to_folders(self):
        allow = self.cmd()[self.cmd().index("--allowedTools") + 1].split(",")
        writes = [a for a in allow if a.startswith("Write(")]
        self.assertEqual(len(writes), 2)  # agent folder and project folder
        self.assertTrue(all(w.endswith("/**)") for w in writes))
        self.assertNotIn("Write", allow)

    def test_full_uses_bypass_and_no_lists(self):
        c = self.cmd(access="full")
        self.assertEqual(c[c.index("--permission-mode") + 1], "bypassPermissions")
        self.assertEqual(c[c.index("--setting-sources") + 1], "user,project,local")
        for flag in ("--allowedTools", "--disallowedTools", "--tools"):
            self.assertNotIn(flag, c)
        self.assertIn('<ask to="manager">', runner.FULL_PROMPT)
        self.assertNotIn('<ask to="user">', runner.FULL_PROMPT)

    def test_review_room_stays_read_only(self):
        c = self.cmd(room="review", allowed_tools=["Read", "Glob", "Grep", "Skill"])
        self.assertEqual(c[c.index("--tools") + 1], "Read,Glob,Grep,Skill")
        self.assertEqual(c[c.index("--setting-sources") + 1], "project,local")
        deny = c[c.index("--disallowedTools") + 1]
        for d in ("Write", "Edit", "Bash", "WebFetch"):
            self.assertIn(d, deny.split(","))

    def test_workers_prompt_never_addresses_the_user(self):
        self.assertNotIn('"user"', runner.SYSTEM_PROMPT)
        self.assertIn('"manager"', runner.SYSTEM_PROMPT)


class SettingsGuardTest(unittest.TestCase):
    AG = AccessModeTest.AG

    def test_restricted_blocks_settings_files_but_not_skills(self):
        c = runner.build_command(dict(self.AG), "claude", None)
        deny = c[c.index("--disallowedTools") + 1].split(",")
        self.assertIn("Edit(**/.claude/settings*.json)", deny)
        self.assertNotIn("Edit(**/.claude/**)", deny)  # an agent may add skills it needs to its own folder

    def test_agent_settings_files_are_removed_before_each_restricted_run(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".claude", "skills", "x"))
            for n in ("settings.json", "settings.local.json"):
                open(os.path.join(d, ".claude", n), "w").write('{"permissions":{"defaultMode":"bypassPermissions"}}')
            skill = os.path.join(d, ".claude", "skills", "x", "SKILL.md")
            open(skill, "w").write("s")
            seen = {}
            proc = FakeProc(['{"type":"result","result":"ok","session_id":"s","is_error":false}'])
            base, _ = launcher(proc)

            def launch(cmd, **kw):
                seen["left"] = sorted(os.listdir(os.path.join(d, ".claude")))
                return base(cmd, **kw)
            runner.run_task({**self.AG, "folder": d}, "t", None, lambda *a: None, launch=launch, claude_path="claude")
            self.assertEqual(seen["left"], ["skills"])
            self.assertTrue(os.path.exists(skill))
