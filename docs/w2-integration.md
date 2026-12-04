# Person 2 integration

Python 3.12 and A2A SDK 1.2.3 are the compatibility target. PyPI lists 1.3.1 as the newest release as of November 17, 2026. [Pinned release](https://pypi.org/project/a2a-sdk/1.2.3/) · [Newer release](https://pypi.org/project/a2a-sdk/1.3.1/)

## Environment

| Setting | Purpose |
| --- | --- |
| `CLAIMFORGE_MODE=fixture` | Deterministic synthetic Claims API and no model requests |
| `CLAIMFORGE_<AGENT>_URL` | Published mesh URL for the service |
| `CLAIMFORGE_BIND` | Listen address, defaults to loopback |
| `CLAIMFORGE_STATE_DIR` | SQLite journal directory used in fixture mode |
| `CLAIMFORGE_A2A_DATABASE_URL` | PostgreSQL SQLAlchemy URL using `postgresql+asyncpg`; provision `a2a` with CREATE and read/write access for the agent database role |
| `CLAIMFORGE_API_URL` | Person 1 Claims API base |
| `CLAIMFORGE_<AGENT>_TOKEN` | Per-agent Claims API bearer token |
| `CLAIMFORGE_<SENDER>_MESH_TOKEN` | Per-sender mesh credential, configured at both ends. Sender can be an agent, router, review worker, learning worker or document desk |
| `CLAIMFORGE_TIMEOUT_<SKILL>` | Per-skill delegation timeout in seconds, default 120 |
| `OPENAI_API_KEY`, `CLAIMFORGE_<AGENT>_MODEL` | OpenAI adapter credentials and per-agent model, default `gpt-4.1-mini` |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` | Optional Langfuse tracing |

Live mode stores admission, execution leases, checkpoints, parked state and delivery acknowledgments
in PostgreSQL `a2a.journal_<agent>_*` tables. Each service applies the idempotent
`common/migrations/001_agent_journal.sql` migration under an advisory lock. A2A SDK projections
are persisted in the same schema. Replicas of a service must share the same database. Fixture mode
uses a separate SQLite journal. This release provisions the live PostgreSQL schema and does not
automatically import prior SQLite data. Source reads and business writes use the Claims API. Business writes and event deliveries use stable idempotency keys. Findings, proposal writes and task projections are queued in the durable journal. A completed A2A investigation can be visible while the API write is awaiting delivery.

## API coordination

The registry in `common/tools.py` defines each route, typed arguments and owning agent. The PRD leaves some response schemas and paths open. The fixture tool responses in `common/fixtures.py` specify the minimal fields the workflows currently consume. In live mode, the API must enforce agent role, task claim scope, idempotency and audit policy. Integration requires confirmation of these additional interfaces.

- Coverage and audit tools supply resolved `policy_refs` and `evidence_refs` where applicable. Recompute supplies `kind`, `amount_usd`, and the effective rate, units, patient responsibility, payment, variance and tolerance in `workings`. Remittance reconciliation reads the existing `GET /claims/{id}` and `GET /claims/{id}/remits` snapshots in cents. The optional `secondary_recovery` coverage-order field maps claim line IDs to independently sourced alternate-payer workings.
- Documents expose a list at `/claims/{claim_id}/documents`. Span lookup returns `ref` and `content_hash`. Packet checks return `missing` and `inconsistent`, and can return `supported_deltas` with resolvable evidence for corrections. The API must substantiate those deltas.
- `GET /learning/instructions/{agent}` returns the active `version` and `instructions`. `GET /learning/memory` filters on payer, CPT, CARC and skill before applying vector similarity to `q`, and returns up to five `memories` containing `memory_id`. The runtime checkpoints the selected version and memories. Model prompts receive local version-controlled instructions and knowledge, bounded tool options and validated boolean tool results. Active remote instructions may suggest an allowlisted tool with an exact `Prefer tool: <name>` line, and memory rows may expose an optional `tool_hint`. Remote prose and raw tool results stay outside the prompt. The model token and step limits are `CLAIMFORGE_MODEL_TOKEN_BUDGET` and `CLAIMFORGE_MODEL_MAX_STEPS`.
- `POST /delegation-edges` records parent, child, case, skill, mode and refusal where applicable. `POST /audit/events` records policy refusals. The API owns hash chaining and SSE.
- The router dispatch hook is `router.dispatch.dispatch`. The outbox consumer provides the screen version and an envelope with line IDs, payer, pseudonymous member, service date, CPT, CARC, and screen reasons. The review worker owns verification dispatch. Reinvestigation input carries `attempt`, `previous_proposal_id`, `verified_finding_ids`, `failed_checks` and `open_concerns` with an agent or skill and optional line IDs. Resolution loads the preceding proposal from its durable journal and only carries forward finding IDs that were present there and outside the corrective scope.
- The document desk sends a user-role A2A data message with the existing Evidence task ID and case context ID, `from_agent=document_desk`, and `{"documentation_received":["authorization"]}` after ingest. The Evidence agent refreshes its packet and the mesh reconciler resumes waiting ancestors.

The FreightLine source, live Claims API, memory and audit services, and labeled benchmark set are needed to verify port parity, live interoperability, and investigation precision and recall.


## Policy section and mixed-action contracts

The Person 2 policy validator uses existing routes. `GET /claims/{id}` supplies claim identity,
payer, service date, and claim lines with CPT and CARC. `GET /policies/{id}` must expose this
normalized policy shape for authoritative validation.

```json
{
  "policy_id": "POL-GS-01",
  "payer_id": "golden-state",
  "effective_from": "2026-01-01",
  "effective_through": null,
  "sections": {
    "authorization": {
      "finding_kinds": ["auth_issue", "improper_denial"],
      "cpts": ["81479"],
      "carcs": ["15", "197"]
    }
  }
}
```

Sections may narrow the policy dates with `effective_from` and `effective_through`. Empty
CPT/CARC sets indicate unrestricted values. Person 1 must supply this agreed normalized
representation or an equivalent representation that Person 2 can adapt.

Single-action handoff still sends the existing `ProposedResolution` to `POST /proposals`.
A mixed case exposes a second A2A data artifact named `claim-resolution-plan` with a total
and line-disjoint, individually valid `ProposedResolution` records. The first artifact
preserves the existing case summary. Mixed-task metadata sets `review_handoff_pending`;
no mixed proposal is automatically published. Person 1 and Person 3 need to confirm
multi-proposal case support, aggregate approval thresholds, and corrective review routing
before enabling publication of the individual records.
