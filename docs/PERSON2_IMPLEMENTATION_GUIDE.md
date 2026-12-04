# ClaimForge Person 2 implementation guide

## A. What Person 2 owns

Person 2 turns a flagged claim into findings and a proposed resolution. Person 1’s Router supplies
a case, claim and line identifiers, screening reasons, payer and service details. The investigation
returns typed findings, evidence and policy references, financial workings, and a draft action for
review. A finding records a specific conclusion about one claim line. A proposal explains what
action to take and how much the lab could recover.

| Owner | Connection to the investigation |
| --- | --- |
| Person 1 | Generates and screens claims, dispatches cases, and owns the Claims API and business-data controls. Person 2 supplies the reusable A2A dispatch/runtime integration. |
| Person 2 | Owns Coverage, Audit, Evidence and Resolution, plus shared messaging, task recovery, model-tool execution and fixture mode. |
| Person 3 | Owns independent Validator and Critic review, Learning, memory and instructions services, review orchestration and benchmark evaluation. Person 2 consumes those service contracts. |
| Person 4 | Owns the dashboard and operator workflow. The investigation produces structured findings and traces that the dashboard can consume through team integrations. |

Person 2’s authority ends at proposing an action. Health insurance adjudication, publication of
reviewed instructions, human approval and payer submission belong to the relevant upstream or
downstream services.

## B. Architecture in plain language

```mermaid
flowchart LR
    S["Person 1 · Claim screening"] --> T["Router sends case"]
    T --> R["Resolution"]
    R --> C["Coverage · Rules and eligibility"]
    R --> A["Audit · Billing and payments"]
    R --> E["Evidence · Supporting documents"]
    C --> E
    C --> D["Fixture responses or Claims API"]
    A --> D
    E --> D
    R --> P["Findings and proposed actions"]
    P -. "Through team integration" .-> V["Person 3 · Independent review"]
    V -.-> H["Human approval"]
```

**Agent-to-Agent (A2A)** is the protocol the services use to communicate. An **Agent Card** is a
JSON description of an agent’s address and skills. **JSON-RPC** sends named operations as JSON
over HTTP. ClaimForge uses `SendMessage` to submit work or follow up and `GetTask` to read its status.

A **task** is one agent’s durable unit of work. **Delegation** creates a child task. Related tasks
share an A2A **context ID**, which ClaimForge sets to the case ID. Each task has its own ID.
An **artifact** is a structured result attached to a task, such as an investigation report.
A task can pause in `TASK_STATE_INPUT_REQUIRED` and continue under its original ID.

| Technology | Purpose | When needed |
| --- | --- | --- |
| Python 3.12, A2A SDK 1.2.3 | Agent implementation and protocol data types. The services advertise A2A protocol version 1.0. | Fixture and live |
| Starlette, Uvicorn, httpx | Serve the cards and JSON-RPC endpoint, and send HTTP requests to services. | Fixture and live |
| Pydantic v2 | Check shapes, types and constraints on envelopes, tool inputs and responses, findings and proposals. | Fixture and live |
| SQLite | Store fixture tasks and checkpoints as local files. | Fixture, built into Python |
| PostgreSQL, psycopg, SQLAlchemy and asyncpg | Run the live journal and SDK task projection in the `a2a` schema. | Live and optional database tests |
| OpenAI adapter | Select permitted tools within a live investigation. The default configured model is `gpt-4.1-mini`. | Live Coverage, Audit and Evidence |
| Langfuse | Optional traces for task, tool and model activity. | Optional live monitoring |
| Docker | Convenient way to start a disposable PostgreSQL instance or Person 1’s demo stack. | Optional |
| Redis, vector-memory services | Team infrastructure for intake and learning. The agents consume service contracts instead of connecting to Redis or a vector store directly. | Team integration |

## C. The investigation agents

All four workflows are in [common/investigation.py](../common/investigation.py). Each corresponding
folder under [agents/](../agents/) contains its entry point, card, tool exports, instructions and knowledge.

| Agent | Inputs and investigation | Tool registry names | Output and communication |
| --- | --- | --- | --- |
| **Coverage**, port 9101 | Uses payer, service date, claim codes, coverage and authorization details to check whether the denial agrees with policy. It distinguishes missing authorization from authorization on file. | `get_eligibility`, `get_coverage_order`, `get_authorizations`, `get_payer_policy`, `search_policy_text`, `check_dx_coverage` | Returns policy-cited eligibility, authorization or denial findings to Resolution. It can ask Evidence for supporting records. |
| **Audit**, port 9102 | Recomputes expected reimbursement from contract and remittance data. It checks for duplicates, incompatible procedure pairs, unit limits and inconsistencies between claim and remittance records. | `get_contract_rate`, `recompute_line`, `find_duplicates`, `check_ncci_ptp`, `check_mue`, `reconcile_remit` | Returns billing findings and reproducible financial workings to Resolution. The delegation allowlist permits Audit to contact Evidence. |
| **Evidence**, port 9103 | Receives claim scope and document requirements. It retrieves records, finds matching text spans, checks packet completeness and verifies source hashes. It can request missing documents and park. | `list_documents`, `get_document`, `find_span`, `check_packet`, `request_documentation` | Returns resolvable citations, document issues and supported changes to its caller. It does not delegate to another agent. A document desk follow-up resumes the same task. |
| **Resolution**, port 9104 | Uses screen reasons or corrective review input to select specialists. It combines findings, calculates recovery, chooses actions, and drafts an appeal, dispute or supported replacement claim when applicable. | No model tool registry entries. Uses shared A2A delegation to Coverage, Audit and Evidence. | Returns a case proposal and, for mixed cases, a separate line-level plan. Live single-action results enter the journal’s Claims API delivery queue. |

A **CPT** code identifies a procedure, an **ICD-10** code identifies a diagnosis, and a **CARC**
explains an adjustment on the insurer’s payment statement, called a **remittance**.
Audit uses NCCI procedure-to-procedure edits and medically unlikely edits to check pairs and units.

The Router sends the first task to Resolution. It belongs to Person 1’s intake and screening flow.
The fixture script reuses [router/dispatch.py](../router/dispatch.py). Validator, Critic and
Learning have cards on ports 9105, 9106 and 9107. On this branch they are service stubs for Person 3’s
review and learning work. They do not independently verify, approve or learn from the fixture hero.

## D. How the PRD requirements map to code

| PRD | Implementation |
| --- | --- |
| **I1 · Services** | Seven separate processes, central ports and skills in `common/config.py`, cards and JSON-RPC in `common/server.py`. |
| **I2 · Shared runtime** | `ClaimAgent` and `Run` in `common/runtime.py` manage checkpointed execution. SQLite and PostgreSQL journals support stable admission keys and leased execution. |
| **I3 · Delegation** | Await, park and fan-out modes, maximum depth and fan-out of three, per-agent allowlists, lineage and cycle checks, and reconciliation of waiting tasks. |
| **I4 · Provider** | `common/provider.py` adapts OpenAI, retries transient model errors and supplies optional Langfuse instrumentation. |
| **I5 · Tool loop** | Model chooses from indexed, scoped tool options. Tool schemas validate requests and responses. Code runs required checks regardless of optional choices. |
| **I6 · Context** | Loads versioned instructions and knowledge, fetches scoped memory in live mode and records the instruction version and selected memory IDs. |
| **I7 · Fixture mode** | Predictable synthetic tool responses from `common/fixtures.py` with the actual A2A transport and no external calls. |
| **I8 · Coverage** | Rules, eligibility, coverage order, authorization and medical necessity checks. Independent policy validation in `common/policy_refs.py`. |
| **I9 · Audit** | Decimal reimbursement calculations and remittance reconciliation. Financial provenance and recovery totals checked in `common/controls.py`. |
| **I10 · Evidence** | Model-selected document and span lookup in live mode, deterministic support checks, document hashes and same-task parking. |
| **I11 · Resolution** | Proposals, mixed-action planning in `common/resolution_plan.py`, and targeted reinvestigation that carries forward verified findings. |
| **I12 · Instructions** | Versioned `instructions.md` and sourced `knowledge/` notes per investigation agent. |

**Recovery.** A checkpoint is a saved step result. A lease gives one worker temporary write
authority. If the process stops, a worker can take over after the lease expires, reuse checkpoints,
and finish under the same task ID. The journal verifies ownership before accepting checkpoints or
completion. Replaying an identical admission key returns the existing task. Conflicting input with
the same key is refused. Live completion and its outgoing writes are saved together. Delivery
uses stable keys so a cooperating recipient can deduplicate after a lost acknowledgment.

**Model use and privacy.** The provider selects allowed tool options within the task deadline and
configured step and token budgets. Local rule code validates the result and computes money.
The model receives scoped options, selected status flags and local guidance. Raw documents and remote
instruction or memory prose stay outside prompts. Remote instructions and memories can contribute
allowlisted tool hints. The runtime records the chosen instruction version and memory IDs.
Tool and task data should remain synthetic.

**Citations and controls.** Evidence spans identify a document, page and offsets. The agent checks
the text and its content hash. Policy references use a policy ID and section. In live mode the
validator reads the claim and policy independently, checks identity and dates, and checks whether
the section supports the finding for the payer, procedure and denial reason. Code changes and
modifiers require source support. Resolution checks filing dates and deduplicates recovery by line.

**Review and correction.** Resolution supports appeal, corrected claim, payment dispute, accept
denial, bill secondary, bill patient, escalate and request more information. Corrective input
can point to a previous proposal, verified finding IDs, failed checks and unresolved concerns.
Resolution retains eligible verified findings and delegates only the targeted work. The original
attempt can have up to two corrective attempts. There is no agent approval or payer submission.

## E. Follow the hero case

1. **Intake.** In the team flow Person 1 produces or ingests the claim, stores claim and remittance
   records, screens the lines and dispatches a case. In the standalone demo `common/fixtures.py`
   supplies CASE-0042 / CLM-10423 directly, and `scripts/hero.py` invokes the same dispatch helper.
2. **Delegation.** Resolution reads the screen reasons and starts specialist work across Coverage,
   Audit and Evidence. All tasks share CASE-0042 as the context but have their own task IDs.
3. **Authorization.** The fixture presents a genetic panel with CARC 197, a denial for missing
   authorization, and a $0 payment. Coverage finds that policy requires authorization and a valid
   authorization was on file. Evidence resolves the supporting letter. The line’s recoverable
   amount is calculated from deterministic reimbursement workings for the $5,420 denied line.
4. **Underpayment.** The metabolic panel has a $100 contract rate, one unit, $0 patient
   responsibility and $61.88 paid. Audit computes `$100 × 1 − $0 − $61.88 = $38.12`.
   The difference exceeds the tolerance, the greater of $5 or 2% of the expected amount.
5. **Proposal.** Resolution validates the sources and combines the two recoverable line amounts.
   The first artifact summarizes the case with a $5,458.12 recovery. The separate plan proposes
   a $5,420 appeal for LINE-42-A and a $38.12 payment dispute for LINE-42-B. The plan validator
   rejects overlapping lines and totals that disagree with the individual proposals.
6. **After investigation.** In the intended workflow the Validator and Critic review the work
   independently before a person approves it. The analyst approves an eligible action, and
   P-003 requires additional manager approval when expected recovery exceeds $5,000. In the
   current mixed-action demo the plan is inspectable while publication awaits team coordination.

The fixture defines input records, coverage facts, policy sections, payment and contract rates.
The running agents perform the delegation, citation checks, arithmetic, action selection and
draft generation. This walkthrough does not use a payer, model, external document store or
production review service.

## F. Where to start reading

```text
agents/{coverage,audit,evidence,resolution}/  Entry points, cards and agent guidance
common/
  config.py, wire.py, envelope.py           Roster, A2A calls and shared contracts
  server.py, runtime.py                     Service startup, delegation and task execution
  store.py, postgres_store.py, migrations/  Durable journals and live schema
  investigation.py, resolution_plan.py     Workflows and mixed-action planning
  tools.py, tool_results.py, provider.py    Tool schemas and model adapter
  controls.py, policy_refs.py, fixtures.py  Source checks, calculation and demo data
router/dispatch.py                         First-hop helper used by Person 1 and the demo
scripts/                                   Mesh and hero launchers
tests/                                     Mesh, safety, policy and PostgreSQL checks
```

Start with [the hero script](../scripts/hero.py), follow dispatch into
[Resolution](../common/investigation.py), then read [the runtime](../common/runtime.py)
and [the supervisor](../common/server.py) to see how the work survives a restart.

## G. Install, run and verify

### Required for the fixture walkthrough

Use Git and Python 3.12. Commands use Bash or Zsh and assume the repository root. Installation
requires access to the Python package index. The running fixture only needs loopback networking.

```sh
git clone --branch Autonomous_Claims_Investigation_Agent https://github.com/rishi-golla/fintechfall26.git
cd fintechfall26
python3.12 --version
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
CLAIMFORGE_MODE=fixture python -m scripts.mesh
```

Use another terminal in the repository while the mesh is running.

```sh
source .venv/bin/activate
for port in 9101 9102 9103 9104 9105 9106 9107; do
  curl --fail --silent --show-error "http://127.0.0.1:$port/.well-known/agent-card.json"
  printf '\n'
done
python -m scripts.hero
```

The hero prints the first artifact as JSON. Important fields are `outcome` (`proposed`),
`findings` (line-level results with `amount_usd`, `workings` and citations),
`proposal.action` (`appeal` in the case summary) and
`proposal.expected_recovery_usd` (`"5458.12"`). Currency is serialized as decimal text.
`instr_version` identifies the instruction version, and `memory_ids` records referenced
memories. The fixture uses deterministic tools and has no recalled live memories.

To inspect the mixed-action artifact, run this after the hero script finishes. The same case
and screen version reuse the completed task.

```sh
python - <<'PY'
import asyncio
import json

import httpx

from common.fixtures import hero
from common.wire import get_task
from router.dispatch import dispatch

async def main():
    async with httpx.AsyncClient(timeout=5) as http:
        task = await dispatch(http, hero(), "hero-v1")
        task = await get_task(http, "resolution", task["id"])
        plan = next(item["parts"][0]["data"] for item in task["artifacts"]
                    if item["name"] == "claim-resolution-plan")
        print(json.dumps(plan, indent=2))
        print("Review handoff pending:", task["metadata"]["review_handoff_pending"])

asyncio.run(main())
PY
```

Expect `appeal` and `payment_dispute` proposals with distinct line and finding IDs, a total
of `"5458.12"` and `Review handoff pending: True`. Stop the services with **Ctrl+C** in the mesh
terminal. For a fresh fixture run, restart with
`CLAIMFORGE_MODE=fixture CLAIMFORGE_STATE_DIR="$(mktemp -d)" python -m scripts.mesh`.
Keep the default journal or reuse the same directory to exercise recovery. For a case waiting
on documents, optionally set `CLAIMFORGE_FIXTURE_DOCUMENT_DELAY` to a positive number of seconds
when starting the fixture mesh to simulate a document desk response.

### Optional automated tests and lint

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt -e . pytest ruff
python -m pytest -q
python -m ruff check common agents scripts tests/test_mesh.py tests/test_investigation_controls.py tests/test_policy_resolution.py tests/test_postgres_journal.py
```

Tests start their own mesh services and need loopback access. PostgreSQL-specific tests skip
when `CLAIMFORGE_TEST_POSTGRES_URL` is unset.

### Optional PostgreSQL tests

Use a disposable UTF-8 database. Its test role needs permission to create tables in `a2a`.
With Docker, run this from the activated test environment. The password below is a disposable
loopback-only test value.

```sh
docker run --rm -d --name claimforge-pg-test -p 127.0.0.1:55432:5432 \
  -e POSTGRES_USER=claimforge -e POSTGRES_PASSWORD=disposable \
  -e POSTGRES_DB=claimforge_test postgres:17-alpine
until docker exec claimforge-pg-test pg_isready -h 127.0.0.1 -U claimforge -d claimforge_test; do
  sleep 1
done
docker exec claimforge-pg-test psql -U claimforge -d claimforge_test -v ON_ERROR_STOP=1 \
  -c 'CREATE SCHEMA IF NOT EXISTS a2a'
export CLAIMFORGE_TEST_POSTGRES_URL=postgresql://claimforge:disposable@127.0.0.1:55432/claimforge_test
python -m pytest -v tests/test_postgres_journal.py
python -m pytest -v
docker stop claimforge-pg-test
unset CLAIMFORGE_TEST_POSTGRES_URL
```

With an existing local PostgreSQL instance, use a connection configured as a test role that
can create databases, or ask the database administrator to create a disposable UTF-8 database
owned by that role. The URL you enter below should point to the new database and use the
role’s configured authentication.

```sh
createdb --template=template0 --encoding=UTF8 claimforge_test
read -r -s CLAIMFORGE_TEST_POSTGRES_URL
export CLAIMFORGE_TEST_POSTGRES_URL
psql "$CLAIMFORGE_TEST_POSTGRES_URL" -v ON_ERROR_STOP=1 -c 'CREATE SCHEMA IF NOT EXISTS a2a'
python -m pytest -v tests/test_postgres_journal.py
python -m pytest -v
unset CLAIMFORGE_TEST_POSTGRES_URL
```

At the `read` command, paste the URL and press **Enter**. The tests apply the journal migration.
Use a test database because tests leave journal tables and rows.

### Optional live mode

Provision the `a2a` schema in a PostgreSQL database and give the agent role permission to
create and write its tables. Export settings in the agent shell or inject them through your
deployment environment. Copying values into `.env` by itself does not configure `scripts.mesh`.

| Setting | What to supply |
| --- | --- |
| `CLAIMFORGE_A2A_DATABASE_URL` | Connection URL using `postgresql+asyncpg://`, with the agent database role. |
| `CLAIMFORGE_API_URL` | Reachable Person 1 Claims API base URL. |
| `CLAIMFORGE_<AGENT>_TOKEN` | The per-agent Claims API bearer credential. |
| `CLAIMFORGE_<SENDER>_MESH_TOKEN` | Matching sender credentials in the calling and receiving services, including Router and any document/review workers. |
| `OPENAI_API_KEY` | Provider credential. `CLAIMFORGE_<AGENT>_MODEL` optionally overrides the model. |
| `CLAIMFORGE_<AGENT>_URL`, `CLAIMFORGE_BIND` | Optional advertised URLs and listen address. Services default to local ports 9101–9107 and the loopback bind. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` | Optional tracing credentials and destination. |

Once the team services and environment are ready, start the mesh:

```sh
source .venv/bin/activate
CLAIMFORGE_MODE=live python -m scripts.mesh
```

Dispatch via the configured team Router using
real case data from those services. The fixture hero launcher is for fixture mode. Startup
creates live journal tables and SDK projections. Older SQLite journal data is not migrated
automatically. See the [integration contract](w2-integration.md) for routes and credentials.

| Symptom | Check |
| --- | --- |
| `python3.12` missing or the version is wrong | Install Python 3.12 and create a fresh virtual environment using it. |
| Missing package or import | Activate `.venv` and reinstall the applicable requirements from the repository root. For tests include `-e . pytest`. |
| Address already in use | Stop the earlier mesh or free the conflicting local port before relaunch. |
| Database connection or schema failure | Confirm the URL, port, role permissions and `a2a` schema. Test the connection with `psql`. |
| Missing environment variable or unauthorized request | Confirm the exports in the launching shell and check that sender credentials match on both ends. |
| Tool, policy or review service unavailable | Check the remaining integration dependencies. Use fixture mode to run the walkthrough offline. |

## H. What has been verified

The [completion report](PERSON2_COMPLETION_REPORT.md) previously recorded **38 tests and 5
subtests** with PostgreSQL 17.9. A fresh run for this guide also passed **38 tests and 5
subtests** against local PostgreSQL 17.9. The seven default-port cards, standalone hero
output, mixed-action artifact and listed Ruff check were exercised separately. The optional
Docker instructions were checked against the repository's PostgreSQL image and the test
configuration. The local PostgreSQL route was used for execution.

The completion report's scenario table covers S01–S08 and D01–D05. The suite verifies
SDK Agent Cards (T5), the hero (T6), delegation refusals (T7), process recovery (T8), concurrency
and documentation resumption (T9), financial safeguards (T10) and privacy boundaries with mocks
(T20). T11’s agent-level code checks are covered. Backend enforcement remains a team dependency.

The fixture hero demonstrates real local message routing, evidence-backed findings, arithmetic
and draft actions. It does not verify live Claims API responses, model quality, production
approval or submission. PostgreSQL tests exercise concurrent admission, lease recovery, state
persistence, delivery replay and an actual A2A process restart using a test handler and receiver.

## I. Integration and current status

The four investigation agents, shared mesh, fixture runner, live PostgreSQL journal, policy
validation, mixed-action planning and corrective workflow are implemented. Person 1 still needs
to provide the agreed authoritative Claims API catalog, remaining tools, document desk and
idempotent publication sinks. Person 3 still needs to supply active instruction and memory
services, independent review, and the held-out dataset and evaluator. Both owners must agree on
multi-proposal publication, aggregate approval and corrective routing. Production
end-to-end verification, live Langfuse export and investigation precision and recall remain open.

See the [PRD](PRD.md), [integration contract](w2-integration.md),
[completion report](PERSON2_COMPLETION_REPORT.md) and [Person 1 demo](../FINAL_DEMO.md).
