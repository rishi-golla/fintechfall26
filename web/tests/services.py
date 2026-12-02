"""Start a fresh synthetic database and the production Next server for browser tests."""
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

env = os.environ.copy()
env["CLAIMFORGE_ENABLE_DEMO_ROLES"] = "1"
env["CLAIMFORGE_API_URL"] = "http://127.0.0.1:8000"
actors = []
for role in ("analyst", "manager"):
    token = secrets.token_urlsafe(32)
    env["CLAIMFORGE_DEMO_" + role.upper()] = token
    actors.append({"id": role, "role": role, "token": token})
env["CLAIMFORGE_REVIEW_ACTORS"] = json.dumps(actors)

with tempfile.TemporaryDirectory() as folder:
    backend = subprocess.Popen(
        [sys.executable, "-m", "app.claims.load", "--sqlite", str(Path(folder) / "demo.db"),
         "--serve", "--hero-review"], cwd="..", env=env,
    )
    frontend = None
    try:
        for _ in range(150):
            if backend.poll() is not None:
                raise RuntimeError("Demo backend exited")
            try:
                with urlopen(env["CLAIMFORGE_API_URL"] + "/workspace/overview", timeout=1):
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError("Timed out waiting for the demo backend")
        node = Path("node_modules/next/dist/bin/next").resolve()
        frontend = subprocess.Popen(["node", str(node), "start", "-H", "127.0.0.1"], env=env)
        raise SystemExit(frontend.wait())
    finally:
        for proc in (frontend, backend):
            if proc and proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
