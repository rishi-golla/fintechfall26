# Person 1 final demo

For the final presentation, run this from the project root after installing
the backend dependencies. It starts a temporary loopback HTTP server, passes
the two synthetic intake events through the projector in reverse order, loads
the seeded proposal, and demonstrates both approvals and payer closure.

    python -m app.claims.walkthrough

The first attempt to submit the $5,458.12 proposal is refused after analyst
approval. Manager approval unlocks submission. Retrying the payer request
returns the original decision. The proposal and deterministic payer decision
are hero-case fixtures. The walkthrough uses SQLite and does not require Redis.

Use a fresh synthetic demo database for each distinct seed or corpus size.
For a local walkthrough with Python 3.12, FastAPI, and Uvicorn installed:

    python -m app.claims.load --sqlite demo.db --serve

Open http://127.0.0.1:8000/docs. Read /cases/CASE-0042, then
/claims/CLM-10423/remits and /claims/CLM-10423/documents. The first line
has a $5,420 authorization denial. The second line paid $61.88 against
$100. The case totals $5,458.12. Stored monetary fields are integer cents.
The claims and evidence routes return synthetic records. The review routes use bearer credentials.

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

The live agent mesh, general agent-generated proposals, browser interaction
latency, and other agents' acceptance tests are outside the local run. The queue projection currently
supports claim ID paging and payer/flagged filters.

## Redis and PostgreSQL intake

On the Compose stack, the simulator publishes claim.submitted and remit.received
events, and the consumer normalizes them, persists the paired snapshot, and
creates a case and routing row. Use a fresh database for a different seed.

    docker compose up -d --build
    docker compose exec backend python -m app.claims.intake publish --count 100
    docker compose exec backend python -m app.claims.intake consume

Redis persists its append-only log in a named volume. A consumer reclaims
abandoned records after 30 seconds and moves invalid messages to the dead-letter
stream after three deliveries. These two event types support immutable demo
claims, including a closed snapshot explicitly marked as missing its remit.
Incremental changes and the other section 9.1 event types still need integration.
An opt-in integration test uses fresh PostgreSQL and Redis services and runs in
the pull request workflow. It tests duplicate/out-of-order input, worker restart
and poison messages. Local unit tests use SQLite.

To seed the hero proposal in the interactive API, use the load command with
--hero-review. Human credentials are operator-defined through
CLAIMFORGE_REVIEW_ACTORS, a JSON list with id, role (analyst or manager), and
token for each person. The standalone walkthrough provisions temporary identities
itself. The simulated filing clock is fixed to the corpus date.
