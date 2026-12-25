#!/usr/bin/env python3
"""Start Agent Office: one command, no installs. Serves the office on localhost and opens the browser."""
import argparse, os, sys, webbrowser

if sys.version_info < (3, 10):
    raise SystemExit(f"Agent Office needs Python 3.10 or newer (this is {sys.version.split()[0]}). Install it from python.org and run again.")

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "engine"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Start Agent Office on localhost.")
    ap.add_argument("--port", type=int, default=8800, help="first port to try (default 8800)")
    ap.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = ap.parse_args(argv)

    import hub, runner
    from paths import OFFICES_DIR
    from runtime import Registry

    try:
        claude = runner.find_claude({})
    except RuntimeError as e:
        claude = None
        print(f"warning: {e}")
    if not claude:
        print("warning: the `claude` command was not found. Install Claude Code (https://claude.com/claude-code), sign in once by "
              "running `claude`, then restart. The office opens, but agents cannot work until then.")
    os.makedirs(OFFICES_DIR, exist_ok=True)
    registry = Registry(OFFICES_DIR)
    srv = None
    for port in range(args.port, args.port + 100):
        try:
            srv = hub.make_hub(registry, port=port)
            break
        except OSError:
            continue
    if srv is None:
        raise SystemExit(f"no free port from {args.port} to {args.port + 99}")
    url = f"http://localhost:{srv.server_address[1]}/"
    print(f"Agent Office running at {url}  (Ctrl+C to stop)", flush=True)
    print("Every agent run uses your own Claude usage.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        registry.stop()


if __name__ == "__main__":
    main()
