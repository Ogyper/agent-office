import os

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(ENGINE_DIR)
OFFICES_DIR = os.environ.get("AGENT_OFFICE_DIR") or os.path.join(REPO_ROOT, "offices")
PACKS_DIR = os.path.join(REPO_ROOT, "packs")
DIST_DIR = os.path.join(REPO_ROOT, "dist")
