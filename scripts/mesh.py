"""Run seven isolated agent processes with the current environment."""
import subprocess
import sys

from common.config import SERVICES


def main():
    processes = []
    try:
        for agent in SERVICES:
            processes.append(subprocess.Popen([sys.executable, "-m", f"agents.{agent}.main"]))
        while True:
            for child in processes:
                try:
                    exit_code = child.wait(timeout=.1)
                except subprocess.TimeoutExpired:
                    continue
                return exit_code
    except KeyboardInterrupt:
        return 0
    finally:
        for child in processes:
            if child.poll() is None:
                child.terminate()
        for child in processes:
            child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
