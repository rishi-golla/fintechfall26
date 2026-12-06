# ClaimForge

ClaimForge investigates denied and underpaid laboratory insurance claims. It checks payer policy,
billing records and supporting documents, then prepares evidence-backed proposals for independent
review and human approval.

## Integrated backend and agents

See [FINAL_DEMO.md](FINAL_DEMO.md) for the PostgreSQL/Redis pipeline and real A2A
transport with deterministic agents reading stored data. Run Alembic migrations
before generating data. The active API is `app.main:app` with `app/api/claims.py`;
the older `app/claims` SQLite demo is retained as an isolated regression fixture.

## Standalone fixture mesh (hardcoded tool responses)

Person 2 built the shared Agent-to-Agent (A2A) runtime and the four investigation agents.
Resolution coordinates Coverage, Audit and Evidence. Each agent runs as a separate HTTP service.
The same workflow runs offline with synthetic fixtures or connects to team services in live mode.

```mermaid
flowchart LR
    A["Person 1 · Screening and Router"] --> R["Resolution"]
    R --> C["Coverage"]
    R --> U["Audit"]
    R --> E["Evidence"]
    C --> E
    R --> P["Findings and proposals"]
    P -. "Production handoff" .-> V["Person 3 · Independent review"]
    V -.-> H["Human approval"]
```

## Quick start with fixture data

You need Git, Python 3.12, a terminal, and free loopback ports 9101–9107. Installation requires
access to the Python package index. The fixture run uses local SQLite files and synthetic data.
Docker, PostgreSQL, Redis and external API credentials are optional for this walkthrough.

From a fresh checkout, run these commands in a POSIX shell such as Bash or Zsh.

```sh
git clone --branch Autonomous_Claims_Investigation_Agent https://github.com/rishi-golla/fintechfall26.git
cd fintechfall26
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
CLAIMFORGE_MODE=fixture python -m scripts.mesh
```

Keep that terminal running. Open a second terminal in the repository and run:

```sh
source .venv/bin/activate
curl --fail --silent --show-error http://127.0.0.1:9104/.well-known/agent-card.json
python -m scripts.hero
```

The first command after activation shows the Resolution Agent Card, which lists its skills and
service address. The hero script prints a JSON investigation result for **CASE-0042 / CLM-10423**.
Look for `outcome: proposed`, `proposal.action: appeal` and
`proposal.expected_recovery_usd: "5458.12"`. That total combines a $5,420 authorization denial
and a $38.12 underpayment. The complete A2A task also contains a separate appeal and payment
dispute in its mixed-action artifact. The guide shows how to inspect both.

Press **Ctrl+C** in the mesh terminal to stop the services. The default journal directory is
`.claimforge/`. Use `CLAIMFORGE_STATE_DIR` to point the mesh at a fresh directory for a clean run.

## Run tests

With the virtual environment active, install the backend and test dependencies and run:

```sh
python -m pip install -r requirements.txt -e . pytest ruff
python -m pytest -q
python -m ruff check common agents scripts tests/test_mesh.py tests/test_investigation_controls.py tests/test_policy_resolution.py tests/test_postgres_journal.py
```

The test suite starts its own agents on loopback ports. Set `CLAIMFORGE_TEST_POSTGRES_URL` to
enable three additional tests against a disposable PostgreSQL database with an `a2a` schema.
The guide gives Docker and local PostgreSQL setup instructions.

## Live mode and further reading

Live mode uses PostgreSQL for the agent journal, the Claims API for source records and writes,
and OpenAI for model-selected investigation tools. Langfuse tracing is optional. Full live
operation depends on team APIs and credentials. Mixed-action plans are available as A2A artifacts
and await agreement on how to publish and review multiple proposals for one case.

- [Person 2 implementation guide](docs/PERSON2_IMPLEMENTATION_GUIDE.md) covers architecture, examples and setup.
- [Person 2 completion report](docs/PERSON2_COMPLETION_REPORT.md) records acceptance results and open dependencies.
- [Person 2 integration contract](docs/w2-integration.md) describes live configuration and payloads.
- [Project requirements (PRD)](docs/PRD.md) describes all workstreams and controls.
- [Person 1 backend demo](FINAL_DEMO.md) covers synthetic intake, screening and Claims API commands.
