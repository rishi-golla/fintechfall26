# Integrated PostgreSQL / Redis / A2A demo

Run from the repository root with Docker Desktop running and your existing `.env`.
The active backend uses async SQLAlchemy and the `core`/`ops` tables. It does not
register the older `app.claims.api` router or use its `cf_` projection tables.
The original `app/claims` SQLite benchmark remains available for regression tests.

## Upgrade and start

```sh
docker compose up --build -d
docker compose exec backend alembic upgrade head
docker compose --profile agents up --build -d agents
```

Migration `0002` adds documents and A2A retry/result fields. It preserves existing
claims and resets old `transport=fixture` deliveries to pending: a simulated
receipt is not a real admission. PostgreSQL 16 continues using `postgres16_data`;
no PostgreSQL 17 volume is opened or converted.

## Existing generator and intake replay

```sh
docker compose exec backend python scripts/demo.py --count 500
```

The original seeded generator is unchanged. The command verifies replay and leaves
cases queued. It no longer calls a fake dispatcher. Existing fixture pointers remain
placeholders; they are not silently converted into supporting documents.

## Stored-document hero through real A2A

```sh
docker compose exec backend python -m sim.main --extended --count 120 --seed 42
docker compose exec backend python -m ingest.worker --once
docker compose exec backend python scripts/investigate.py --case-id CASE-0042
```

The extended adapter retains main's hero (`CLM-10423` / `CASE-0042`) and R-01–R-11
scenarios. It converts integer cents to exact decimal dollars before ingestion.
Each supplied synthetic document is stored with its text, page map, and content hash.
Other seeds get distinct IDs. Repeating the same seed is idempotent.

The agent profile runs seven HTTP services. Resolution delegates to Coverage, Audit,
and Evidence using the existing A2A helper. `CLAIMFORGE_MODE=fixture` disables model
calls, while `CLAIMFORGE_TOOL_SOURCE=api` makes those agents read the actual backend
and its stored documents instead of the hardcoded tool-result fixture.

The hero should return an appeal proposal for $5,458.12. This is an unapproved
synthetic proposal, not a verified appeal or payer submission. The backend polls
Resolution and stores its task snapshot on the routing entry, updating the case to
`proposed`. Admission alone sets `investigating`, not `proposed`.

Open http://localhost:8000/docs and inspect:

- `GET /claims/CLM-10423`
- `GET /claims/CLM-10423/remits`
- `GET /claims/CLM-10423/documents`
- `GET /documents/DOC-AUTH-42/content`
- `GET /cases/CASE-0042` (dispatch state plus the stored investigation artifact)
- `GET /metrics/overview`

Repeat `scripts/investigate.py` for the same case: it should retain the same remote
task ID. To run a continuous bounded dispatcher:

```sh
docker compose exec backend python -m router.main --limit 20
```

Failures retain queued work with exponential backoff. A crash after remote admission
but before local commit retries the same case/version key; the receiver deduplicates.
The poller rotates pending tasks so parked cases do not permanently starve later tasks.

## Validation

```sh
docker compose exec backend pytest -q -p no:cacheprovider
docker compose exec backend ruff check --no-cache .
```

The PostgreSQL integration tests add synthetic records and should be enabled only
in a separate migrated development/test stack:

```sh
docker compose exec -e CLAIMFORGE_INTEGRATION_TESTS=1 backend pytest -q tests/test_backend_integration.py
```

`BACKEND_PORT` and `POSTGRES_PORT` can isolate another Compose project's host ports.
The application still reaches `db:5432` and `redis:6379` internally.

## Boundaries

- Canonical money is decimal dollars. Compatibility aliases include `claim_id`,
  `payer`, and `case_id`; amounts are not silently exposed as integer cents.
- `/claims` accepts `after` or the older `cursor` parameter and payer/status/flagged
  filters. These are one set of routes over one database, not two routers.
- Tools expose explicitly synthetic policy/source behavior. This is not complete
  clinical/reference-data coverage or production authorization. Scope checks prevent
  accidental cross-claim tool reads, but headers are not authentication credentials.
- Claims/remit values are still immutable fixture snapshots. Full normalized source
  tables, policy enforcement, role isolation, SSE and answer-key evaluation remain.
- Existing agent runtime journals remain SQLite in the persistent `agent_state` volume
  in fixture mode. This integration does not replace Person 2's task runtime storage.
- Person 3's verification/learning module is preserved and tested separately; it is
  not automatically wired into the investigation approval flow by this change.
- No model calls, human approvals, actual payer submissions, or money movement.

Stop containers while preserving data:

```sh
docker compose --profile agents down
```

## Separate dashboard demo

See `web/README.md` for the standalone dashboard launcher. It uses a temporary
SQLite database, the `app.claims` demo API, seeded proposals, and simulated payer
results. It is not connected to the PostgreSQL/Redis backend described above.


## Shared workspace integration

Migration `0003` persists verification, audit events, benchmark evidence, and
instruction publications. `scripts/investigate.py` now reviews completed A2A
artifacts with Person 3's deterministic critic and validator against stored
claim/document sources. Split line proposals retain investigator evidence hashes.
Human/model review requirements remain visible; no verification result submits
an appeal or records recovered money.

Use `web/README.md` to launch the shared frontend. It reads PostgreSQL-backed
workspace projections and displays verification, audit, and learning records.
The legacy SQLite launcher and simulated human/payer workflow remain separate.
The shared UI uses polling; it does not expose the disconnected fixture buttons.

The latest dashboard integration edits have not been tested or built, at the
user's request. Earlier passing tests do not validate these latest edits.
