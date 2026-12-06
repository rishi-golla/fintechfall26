"""Load synthetic snapshots and verify replay on PostgreSQL or a local demo database."""
import argparse
import json
import time
from functools import partial

from .store import execute, ingest, initialize, postgres_db, session, sqlite_db
from .world import corpus


def counts(db):
    return {table: execute(db, f"SELECT COUNT(*) AS n FROM cf_{table}").fetchone()["n"]
            for table in ("claim", "case", "route")}


def load(factory, count, seed):
    expected_cases = matches = extra = missed = 0
    started = time.perf_counter()
    with session(factory) as db:
        initialize(db)
        for claim, truth in corpus(count, seed):
            result = ingest(db, claim)
            rules = {r["rule"] for r in result["reasons"]}
            expected_cases += bool(truth)
            matches += len(truth & rules)
            extra += len(rules - truth)
            missed += len(truth - rules)
        first = counts(db)
    seconds = time.perf_counter() - started
    if first != {"claim": count, "case": expected_cases, "route": expected_cases}:
        raise ValueError("Counts differ from this corpus. Use a dedicated empty demo database.")
    for _ in range(2):
        with session(factory) as db:
            for claim, _ in corpus(count, seed):
                ingest(db, claim)
            if counts(db) != first:
                raise AssertionError("Replay changed counts")
    return dict(counts=first, first_load_seconds=round(seconds, 3), replays=2,
                rule_matches=matches, unexpected_rules=extra, missed_rules=missed,
                rule_precision=matches / (matches + extra), rule_recall=matches / (matches + missed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", help="Local demo database path. Default: configured PostgreSQL.")
    parser.add_argument("--count", type=int, default=50000, choices=range(1,50001), metavar="1..50000")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--hero-review", action="store_true", help="Seed the human-review demo proposal")
    parser.add_argument("--serve", action="store_true", help="Serve the read API locally after verification")
    args = parser.parse_args()
    factory = partial(sqlite_db, args.sqlite) if args.sqlite else postgres_db
    print(json.dumps(load(factory, args.count, args.seed), indent=2), flush=True)
    if args.hero_review:
        from .review import seed_hero_review
        with session(factory) as db:
            seed_hero_review(db)
    if args.serve:
        import uvicorn

        from .api import demo_app
        uvicorn.run(demo_app(factory), host="127.0.0.1", port=8000)
