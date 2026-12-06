"""Cross-platform entry point; run from the repository root."""

import argparse
import subprocess
import sys

COMMANDS = {
    "agents": ["docker", "compose", "--profile", "agents", "up", "--build", "-d", "agents"],
    "investigate": ["docker", "compose", "exec", "backend", "python", "scripts/investigate.py"],
    "infra": ["docker", "compose", "up", "-d", "db", "redis"],
    "up": ["docker", "compose", "up", "--build", "-d"],
    "down": ["docker", "compose", "--profile", "agents", "down"],
    "migrate": ["docker", "compose", "exec", "backend", "alembic", "upgrade", "head"],
    "seed": ["docker", "compose", "exec", "backend", "python", "scripts/demo.py", "--count", "500"],
    "demo": ["docker", "compose", "exec", "backend", "python", "scripts/demo.py"],
    "sim": ["docker", "compose", "exec", "backend", "python", "-m", "sim.main"],
    "ingest": ["docker", "compose", "exec", "backend", "python", "-m", "ingest.worker"],
    "router": ["docker", "compose", "exec", "backend", "python", "-m", "router.main"],
    "test": ["docker", "compose", "exec", "backend", "pytest", "-q", "-p", "no:cacheprovider"],
    "lint": ["docker", "compose", "exec", "backend", "ruff", "check", "--no-cache", "."],
}
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=COMMANDS)
    args, extra = parser.parse_known_args()
    sys.exit(subprocess.call(COMMANDS[args.command] + extra))
