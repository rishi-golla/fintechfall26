# Person 2 integration

Python 3.12 and A2A SDK 1.2.3 are the compatibility target. PyPI lists 1.3.1 as the newest release as of November 17, 2026. [Pinned release](https://pypi.org/project/a2a-sdk/1.2.3/) · [Newer release](https://pypi.org/project/a2a-sdk/1.3.1/)

## Environment

| Setting | Purpose |
| --- | --- |
| `CLAIMFORGE_MODE=fixture` | Deterministic synthetic Claims API and no model requests |
| `CLAIMFORGE_<AGENT>_URL` | Published mesh URL for the service |
| `CLAIMFORGE_BIND` | Listen address, defaults to loopback |
| `CLAIMFORGE_STATE_DIR` | Persistent journal volume for task leases, admission, checkpoints and event retries |
| `CLAIMFORGE_A2A_DATABASE_URL` | Async SQLAlchemy PostgreSQL URL using `postgresql+asyncpg`; provision the `a2a` schema before launch |
| `CLAIMFORGE_API_URL` | Person 1 Claims API base |
| `CLAIMFORGE_<AGENT>_TOKEN` | Per-agent Claims API bearer token |
| `CLAIMFORGE_<SENDER>_MESH_TOKEN` | Per-sender mesh credential, configured at both ends. Sender can be an agent, router, review worker, learning worker or document desk |
| `CLAIMFORGE_TIMEOUT_<SKILL>` | Per-skill delegation timeout in seconds, default 120 |
| `OPENAI_API_KEY`, `CLAIMFORGE_<AGENT>_MODEL` | OpenAI adapter credentials and per-agent model, default `gpt-4.1-mini` |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` | Optional Langfuse tracing |

In live mode the SDK task store persists A2A projections in the `a2a` schema. The lease and checkpoint journal still requires a persistent local volume; restarting with a different volume loses its recovery state. Run one journal volume per service. Source reads and business writes use the Claims API. Business writes and event deliveries use stable idempotency keys.

## API coordination

The registry in `common/tools.py` defines each route, typed arguments and owning agent. The PRD leaves some response schemas and paths open. The fixture tool responses in `common/fixtures.py` specify the minimal fields the workflows currently consume. In live mode, the API must enforce agent role, task claim scope, idempotency and audit policy. Integration requires confirmation of these additional interfaces.

- Coverage and audit tools supply resolved `policy_refs` and `evidence_refs` where applicable. Recompute supplies `kind`, `amount_usd`, and the effective rate, units, patient responsibility, payment, variance and tolerance in `workings`.
- Documents expose a list at `/claims/{claim_id}/documents`. Span lookup returns `ref` and `content_hash`. Packet checks return `missing` and `inconsistent`, and can return `supported_deltas` with resolvable evidence for corrections. The API must substantiate those deltas.
- `GET /learning/instructions/{agent}` returns the active `version` and `instructions`. `GET /learning/memory` filters on payer, CPT, CARC and skill before applying vector similarity to `q`, and returns up to five `memories` containing `memory_id`. The runtime checkpoints the selected version and memories. Model prompts use a bounded view of tool options and validated boolean tool results. Free-form instruction, source and memory text remain in the runtime.
- `POST /delegation-edges` records parent, child, case, skill, mode and refusal where applicable. `POST /audit/events` records policy refusals. The API owns hash chaining and SSE.
- The router dispatch hook is `router.dispatch.dispatch`. The outbox consumer provides the screen version and an envelope with line IDs, payer, pseudonymous member, service date, CPT, CARC, and screen reasons. The review worker owns verification dispatch. Reinvestigation input carries `attempt`, `failed_checks` and `open_concerns` with an agent or skill and optional line IDs.
- The document desk sends a user-role A2A data message with the existing Evidence task ID and case context ID, `from_agent=document_desk`, and `{"documentation_received":["authorization"]}` after ingest. The Evidence agent refreshes its packet and the mesh reconciler resumes waiting ancestors.

The FreightLine source, live Claims API, memory and audit services, and labeled benchmark set are needed to verify port parity, live interoperability, and investigation precision and recall.
