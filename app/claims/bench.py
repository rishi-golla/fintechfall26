"""Measure loopback HTTP response latency against a running, seeded Claims API."""
import argparse
import json
import math
import time
from urllib.request import urlopen


def measure(base, repeats=100):
    paths = ("/claims?flagged=true&limit=50", "/claims?payer=golden-state&limit=50",
             "/cases?limit=50", "/cases/CASE-0042")
    report = {}
    for path in paths:
        samples = []
        for trial in range(repeats + 1):
            start = time.perf_counter()
            with urlopen(base.rstrip("/") + path, timeout=5) as response:
                body = json.load(response)
            elapsed = (time.perf_counter() - start) * 1000
            if not (body.get("items") or body.get("case_id")):
                raise ValueError(f"Empty benchmark response for {path}")
            if trial:
                samples.append(elapsed)
        report[path] = round(sorted(samples)[math.ceil(.95 * repeats) - 1], 2)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    print(json.dumps(measure(args.base), indent=2))
