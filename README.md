# ClaimForge

## Integrated backend and agents

See [FINAL_DEMO.md](FINAL_DEMO.md) for the PostgreSQL/Redis pipeline and real A2A
transport with deterministic agents reading stored data. Run Alembic migrations
before generating data. The active API is `app.main:app` with `app/api/claims.py`;
the older `app/claims` SQLite demo is retained as an isolated regression fixture.

## Standalone fixture mesh (hardcoded tool responses)

Use Python 3.12. The seven processes listen on ports 9101–9107. They serve A2A 1.0 Agent Cards and JSON-RPC `SendMessage` and `GetTask`.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
CLAIMFORGE_MODE=fixture python -m scripts.mesh
```

In another terminal, dispatch the hero through the router and print the proposal.

```sh
source .venv/bin/activate
python -m scripts.hero
```

Fixture mode has no API, model, database service or tracing dependencies at runtime. Agent task journals use SQLite under `CLAIMFORGE_STATE_DIR` (default `.claimforge`). Use a fresh directory for a clean demo, or retain the directory to exercise recovery. When a fixture case is missing documents, set `CLAIMFORGE_FIXTURE_DOCUMENT_DELAY` to a positive number of seconds to let the simulated desk respond automatically.

```sh
python -m pip install pytest
python -m pytest -q
```

The suite launches seven subprocesses on loopback ports. It verifies Agent Cards and dispatch (T5), hero artifacts (T6), delegation refusals (T7), Audit restart (T8), load and documentation follow-up (T9), model schema validation (T10), and the model prompt boundary (T20).

## Live integration

See [the integration contract](docs/w2-integration.md) for environment variables, API response shapes, and the remaining teammate dependencies.
