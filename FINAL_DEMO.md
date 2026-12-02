# Person 1 final demo

Use a fresh synthetic demo database for each distinct seed or corpus size.
For a local walkthrough with Python 3.12, FastAPI, and Uvicorn installed:

    python -m app.claims.load --sqlite demo.db --serve

Open http://127.0.0.1:8000/docs. Read /cases/CASE-0042, then
/claims/CLM-10423/remits and /claims/CLM-10423/documents. The first line
has a $5,420 authorization denial. The second line paid $61.88 against
$100. The case totals $5,458.12. Stored monetary fields are integer cents.
The service provides read-only synthetic records.

For the backend team's PostgreSQL Compose stack, configure its .env and run:

    docker compose up -d --build
    docker compose exec backend python -m app.claims.load
    python -m app.claims.bench

The loader creates dedicated cf_ projection tables. It accepts normalized
claim/remit snapshots and commits the case, rule results and outbox together.
Replay rejects a changed snapshot at the same ID. This is a scale fixture,
not a mutable claim lifecycle. The existing health endpoint remains available.
To run the sender after integrating the team's agent branch and configuring
its mesh credentials and service URLs:

    python -m app.claims.worker

A worker locks a single eligible row, uses the team's case/version dispatch key,
and records the returned task ID. Multiple PostgreSQL workers skip locked rows.
The receiver must honor idempotency on retries.

## Verification

    python -m unittest discover -s tests
    python -m app.claims.bench

The benchmark runs 100 sequential loopback HTTP requests per route after
warmup. The load run checks rule-level precision and recall against deterministic
scenario expectations, then repeats ingest twice. In a local SQLite run,
50,000 snapshots produced 7,506 cases and 7,506 outbox entries. All 12,512
expected claim/rule pairs matched. This corpus covers R-01 through R-11 and
clean paid controls; it is separate from the full scenario/decoy benchmark.
The tests exercise the PRD hero, contract tolerance, cursor paging, history,
conflicting replay and crash/retry with an idempotent receiver double.

PostgreSQL, the live agent mesh, Redis Streams, browser interaction latency,
the full review/approval and payer flows, and the other agents' acceptance
tests are outside the locally verified run. The queue projection currently
supports claim ID paging and payer/flagged filters.
