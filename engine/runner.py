import glob, json, os, re, shutil, subprocess, threading

DENIED = ["Read(**/.env)", "Read(**/.env.*)", "Read(//**/.ssh/**)", "Read(~/.ssh/**)", "Read(~/.aws/**)",
          "Read(**/credentials*)", "Edit(**/.claude/**)",
          "Bash(rm:*)", "Bash(git push:*)", "Bash(curl:*)",
          "Bash(wget:*)", "Bash(del:*)", "Bash(rmdir:*)", "Bash(rd:*)", "Bash(Remove-Item:*)", "Bash(powershell:*)", "Bash(pwsh:*)",
          "Bash(cmd:*)", "Bash(git reset:*)", "Bash(git clean:*)", "Bash(git checkout:*)", "Bash(git restore:*)", "Bash(npx:*)",
          "Bash(pip install:*)", "Bash(ssh:*)", "Bash(scp:*)"]
PATH_TOOLS = {"Write": "Write", "Edit": "Edit", "NotebookEdit": "Edit", "Read": "Read", "Glob": "Read", "Grep": "Read"}


def folder_rule(folder):
    """Absolute-path permission pattern (`//c/dir/**` form, verified against the bundled claude on Windows)."""
    p = os.path.abspath(folder).replace("\\", "/").rstrip("/")
    if len(p) > 1 and p[1] == ":":
        p = "/" + p[0].lower() + p[2:]
    return "/" + p + "/**"


def scoped_tools(allowed, folder):  # folder: one path or a list of paths
    """Bare file tools become rules limited to the agent folder; other entries (Skill, Bash(...)) pass through."""
    out, folders = [], [folder] if isinstance(folder, str) else folder
    for t in allowed:
        kind = PATH_TOOLS.get(t)
        out += [f"{kind}({folder_rule(f)})" for f in folders] if kind else [t]
    return list(dict.fromkeys(out))
# Single line on purpose: a .cmd shim on Windows mangles newlines in args.
SYSTEM_PROMPT = (
    'If you are blocked and need information from a colleague (by id) or from "manager", '
    'output exactly one block <ask to="ID">question</ask> as the very last thing in your final message, then stop. '
    "Decide tiny reversible visual or naming choices yourself and mention them in your summary. "
    'Use <ask to="manager" kind="decision">question</ask> only for real choices between options; '
    "you never talk to the founder: every question for the founder goes to the manager, who decides or takes it to the founder. "
    "Never guess or assume instead of asking. Never publish, send messages or email, make payments, delete files, "
    "run git push, or read .env files. Only write inside your working folders (your agent folder and the project folder). "
    "Be brief everywhere: short plain sentences, no headings, no repeated background. Your final message is one <summary> block of at most 80 words: what was done, file paths of outputs, what is pending."
)
# restricted workers may build, install, and add skills to their own folder; only the settings files that grant permissions stay locked
OPEN_DENIED = [d for d in DENIED if d not in ("Bash(npx:*)", "Bash(pip install:*)", "Edit(**/.claude/**)")] + [
    "Edit(**/.claude/settings*.json)"]  # restricted workers may build and install
REVIEW_ROOM = "review"  # agents in this room only score: no ask protocol, no side effects
REVIEW_PROMPT = ("You are a white-hat security reviewer. Never ask questions or use <ask> blocks. Never publish, send messages, "
                 "delete or modify files, or read .env or secret files. You may only read code. Report only evidence-based findings "
                 "with file:line, never speculation. Put each security finding in fixes prefixed [CRITICAL], [HIGH], [MEDIUM] or [LOW]. "
                 "Any CRITICAL or HIGH finding caps the score at 2; a MEDIUM finding caps it at 3. "
                 "Reply with only the requested JSON object.")
REVIEW_DENIED = ["Write", "Edit", "NotebookEdit", "Bash", "WebFetch", "WebSearch", "Read(~/.claude/**)", "Read(~/.config/**)",
                 "Read(**/.git/**)", "Read(**/secrets*)", "Read(**/*.pem)", "Read(**/*.key)", "Read(**/id_rsa*)"]
ASK_RE = re.compile(r'<ask to="([a-z0-9-]{1,40})"(?: kind="([a-z]{1,20})")?>(.*?)</ask>', re.S)


SUMMARY_RE = re.compile(r"<summary>(.*?)</summary>", re.S)
ASK_TAG_RE = re.compile(r"</?ask(?=[\s>/])[^>]*>", re.I)


PARTIAL_ASK_RE = re.compile(r"</?ask[^>]*$", re.I)


def clean_text(text, limit):
    """Untrusted text for another agent: ask tags removed (to a fixed point, so reassembly fails), capped, no dangling `<ask`."""
    text = text if isinstance(text, str) else ""
    prev = None
    while prev != text:
        prev, text = text, ASK_TAG_RE.sub("", text)
    return PARTIAL_ASK_RE.sub("", text[:limit])


def extract_summary(final_text, limit=1500):
    """Last non-empty <summary> block, else the head of final_text, cleaned by clean_text."""
    text = final_text if isinstance(final_text, str) else ""
    m = SUMMARY_RE.findall(text)
    block = m[-1].strip() if m else ""
    return clean_text(block or text, limit)


def clean_env(env):
    keep = {"CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH"}  # user auth / Windows needs, not session markers
    return {k: v for k, v in env.items() if k in keep or (k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_"))}


FULL_PROMPT = ("You work for the founder inside the project folder you were started in. Use every tool and skill you have. "
               'Before you git push, publish, send a message or email, spend money, or delete files the founder did not ask you to delete, '
               'ask first: output exactly one block <ask to="manager">question</ask> as the very last thing in your final message, then stop. '
               "Decide small choices (order of steps, naming, layout) yourself and say so in the summary; ask only for real decisions you cannot make, and put all your questions in one ask block. Be brief: short plain sentences, no headings. "
               "Your final message is one <summary> block of at most 80 words: what was done, file paths of outputs, what is pending.")


def build_command(agent, claude_path, resume):
    if agent.get("full") or agent.get("access") == "full":  # unrestricted: all tools, all user skills and plugins, no permission prompts (headless cannot answer them)
        cmd = [claude_path, "-p", "--model", agent["model"], "--output-format", "stream-json", "--verbose",
               "--permission-mode", "bypassPermissions", "--setting-sources", "user,project,local", "--append-system-prompt", FULL_PROMPT]
        if agent.get("effort"):
            cmd += ["--effort", agent["effort"]]
        return cmd + (["--resume", resume] if resume else [])
    allowed = list(agent.get("allowed_tools") or [])
    is_review = agent.get("room") == REVIEW_ROOM
    root = agent.get("root") or agent["folder"]
    # reviewers read their own project's folder (agents/<project>/), never another project's; no project = whole office root
    scope = (os.path.dirname(agent["folder"]) if agent.get("project") else root) if is_review else agent["folder"]
    if agent.get("skills") and "Skill" not in allowed:
        allowed.append("Skill")  # synced skills (skills_sync.py) are loaded through the project setting source
    extra = list(agent.get("extra_folders") or [])  # project code folders outside the agent folder (config resolves them)
    mcp = agent.get("mcp") or {}
    launcher = os.path.join(root, "browser_launch.py").replace("\\", "/")
    browser = f"python -X utf8 {launcher}"
    if agent.get("browser"):
        allowed.append(f"Bash({browser}:*)")  # the only shell command this agent may run
    allowed += [f"mcp__{n}__{x}" for n, s in mcp.items() for x in s["tools"]]  # per-tool opt-in, never a whole server
    cmd = [claude_path, "-p", "--model", agent["model"], "--output-format", "stream-json", "--verbose"]
    if agent.get("effort"):
        cmd += ["--effort", agent["effort"]]
    open_mode = agent.get("access") == "restricted" and not is_review  # all tools and user skills, guarded by the deny list
    bare = list(dict.fromkeys(t.split("(")[0] for t in allowed if not t.startswith("mcp__")))
    if not open_mode:
        cmd += ["--tools", ",".join(bare)]  # "" = no tools
    for f in extra:
        cmd += ["--add-dir", f]
    if resume:
        cmd += ["--resume", resume]
    if allowed:
        cmd += ["--allowedTools", ",".join(scoped_tools([x for x in allowed if not x.startswith("mcp__")], [scope] + extra)
                                           + [x for x in allowed if x.startswith("mcp__")])]
    deny = list(OPEN_DENIED if open_mode else DENIED)
    if is_review:
        deny += REVIEW_DENIED + ["Read(" + folder_rule(root)[:-3] + "/data/**)"]
    cmd += ["--setting-sources", "user,project,local" if open_mode else "project,local", "--disallowedTools", ",".join(deny), "--append-system-prompt",
            REVIEW_PROMPT if is_review else SYSTEM_PROMPT + (
                f" To open a page for the web tools run exactly `{browser} <https URL>` and use the cdp_endpoint and target_id it prints."
                if agent.get("browser") else ""),
            "--strict-mcp-config", "--mcp-config",
            json.dumps({"mcpServers": {n: {"command": s["command"], "args": s.get("args", [])} for n, s in mcp.items()}},
                       separators=(",", ":"))]
    return cmd


def parse_ask(text):
    m = ASK_RE.findall(text or "")
    if not m:
        return None
    to, kind, q = m[-1]
    return {"to": to, "question": q.strip(), **({"kind": kind} if kind == "decision" else {})}


def _ver(p):
    v = os.path.basename(os.path.dirname(os.path.dirname(p)))
    return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))


def find_claude(config, which=shutil.which, localappdata=None):
    """config claude_path > PATH > newest bundled desktop-app claude.exe."""
    p = (config or {}).get("claude_path")
    if p:
        return p
    p = which("claude")
    if p and not p.lower().endswith((".cmd", ".bat")):
        return p
    base = localappdata if localappdata is not None else os.environ.get("LOCALAPPDATA", "")
    found = glob.glob(os.path.join(glob.escape(base), "Claude-Data", "*", "claude-code", "*", "*", "claude.exe"))
    if found:
        return max(found, key=_ver)
    if p:  # a .cmd shim mangles newlines and quotes in arguments
        raise RuntimeError(f"only a .cmd shim of claude was found ({p}); install Claude Code with its native installer or put claude.exe on PATH")
    return None


def _target(inp):
    for k in ("file_path", "path", "pattern", "command", "url", "query"):
        if isinstance(inp.get(k), str):
            return inp[k][:80]
    return ""


def _fail(error, **kw):
    return {"session_id": "", "final_text": "", "ask": None, "usage": {}, "ok": False, "error": error, **kw}


def run_task(agent, task, resume, on_event, launch=subprocess.Popen, claude_path=None, timeout=1800.0):
    path = claude_path or find_claude({})
    if not path:
        return _fail("claude binary not found on PATH")
    if agent.get("access") == "restricted" and agent.get("room") != REVIEW_ROOM:
        # settings files in the agent folder could grant itself permissions (e.g. written through a shell redirect): drop them every run
        for n in ("settings.json", "settings.local.json"):
            try:
                os.remove(os.path.join(agent["folder"], ".claude", n))
            except OSError:
                pass
    try:
        p = launch(build_command(agent, path, resume), cwd=agent["folder"], env=clean_env(os.environ),
                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                   text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        return _fail(f"cannot start claude: {e}")
    agent["_proc"] = p  # lets the office stop this run when the agent is fired
    err = []
    t = threading.Thread(target=lambda: err.extend(p.stderr.read().splitlines()), daemon=True)
    t.start()
    try:
        p.stdin.write(task)
    except OSError:
        pass  # child died early; exit code/stderr below explain it
    finally:
        try:
            p.stdin.close()
        except OSError:
            pass
    res, last_text, timed_out = None, "", []

    def _expire():
        timed_out.append(1)
        try:
            p.kill()
        except OSError:
            pass
    timer = threading.Timer(timeout, _expire)
    timer.daemon = True
    timer.start()
    for line in p.stdout:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "assistant":
            content = (ev.get("message") or {}).get("content") or []
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    inp = b.get("input")
                    try:
                        on_event("tool", {"tool": b.get("name", ""), "target": _target(inp if isinstance(inp, dict) else {})})
                    except Exception:
                        pass  # a broken callback must not orphan the child
                elif b.get("type") == "text":
                    last_text = b.get("text", "")
        elif ev.get("type") == "result":
            res = ev
    rc = p.wait()
    timer.cancel()
    t.join(timeout=2)
    if timed_out:
        return _fail(f"timeout after {timeout:g}s")
    if res is None or rc != 0 or res.get("is_error"):
        stderr_last = next((l for l in reversed(err) if l.strip()), "")
        rtext = (res or {}).get("result") or ""
        first, second = (rtext, stderr_last) if (res or {}).get("is_error") else (stderr_last, rtext)
        e = first or second or f"claude exited {rc} without a result"
        return _fail(e.strip() if isinstance(e, str) else str(e), session_id=(res or {}).get("session_id", ""))
    text = res.get("result") or last_text
    return {"session_id": res.get("session_id", ""), "final_text": text, "ask": parse_ask(text),
            "usage": res.get("usage") or {}, "ok": True, "error": None}
