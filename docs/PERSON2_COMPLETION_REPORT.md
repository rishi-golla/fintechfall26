# ClaimForge Person 2 completion report

Verified on December 3, 2026 using Python 3.12, A2A SDK 1.2.3, and a disposable local PostgreSQL 17.9 instance.

## A. Remaining independently implementable Person 2 tasks

None identified within the requested workstreams. Live journal storage and recovery, mixed-action planning and validation, and authoritative policy-reference checking have implementation and test coverage. The review publication and authoritative service dependencies below require coordination.

## B. External integration and coordination blockers

| Owner | Dependency | Verification boundary |
| --- | --- | --- |
| Person 1 | Publish the validated policy section representation on the existing `GET /policies/{id}` route. The required identity, effective interval and section applicability fields are documented in `docs/w2-integration.md`. The client checks authoritative claim context with the existing `GET /claims/{id}` response. | Success and mismatches tested with HTTP mocks. The policy service is unavailable in this checkout. |
| Person 1 | Supply the remaining Coverage, Audit and Evidence tool endpoints, document desk and idempotent Claims API sinks for task projections, findings, proposals and delegation/audit events. Proposal creation and its review outbox must be atomic, with independent authorization and anti-upcoding controls. | Real PostgreSQL journal and A2A execution tested with a projection receiver double. A lost response after an idempotent write was tested separately. |
| Person 1 and Person 3 | Agree how `POST /proposals` and the review worker accept multiple individually valid `ProposedResolution` records for one case and attempt. Confirm review ordering, supersession on reassessment, and aggregate P-003 approval thresholds. | The tested secondary A2A artifact contains the disjoint plan. The existing case summary remains the first artifact. Mixed tasks mark `review_handoff_pending` and hold publication pending agreement. Single-action publication keeps the existing endpoint and payload. |
| Person 3 | Supply instruction publications, scoped vector-ranked memory, the review worker/verifier, evaluator and labeled benchmark data. Review messages supply prior proposal ID, verified finding IDs, failed checks and unresolved concerns. | Instruction/memory and corrective routing exercised with mocks and fixture cases. Live review and benchmark targets remain unverified. |
| Deployment | Provision the `a2a` PostgreSQL schema and role, service credentials, mesh credentials, OpenAI and Langfuse configuration. | Verified with a local PostgreSQL instance and test credentials. Production credentials, external trace delivery and live tools remain unverified. |

## C. Actual acceptance test results

The full test command was `CLAIMFORGE_TEST_POSTGRES_URL=postgresql://… python -m pytest -v`.
The run passed 38 tests and 5 subtests with no skips. Ruff passed on the Person 2 files, and `git diff --check` passed. The PostgreSQL integration tests were enabled against PostgreSQL 17.9. Tests cover an OS subprocess
exit with durable checkpoints, lease takeover, conflicting duplicate admission, a concurrent
parked-task resume, stale delivery acknowledgment, and replay after a receiver commits then drops
the response. The live-mode A2A restart test uses a real HTTP projection receiver and a
database-backed SDK task projection with a test agent handler.

| Acceptance | Test evidence |
| --- | --- |
| T5 | `test_cards_hero_and_guards` boots all seven fixture services and validates each card with the installed SDK. |
| T6 | `test_cards_hero_and_guards` and `test_screened_hero_reaches_proposal` verify genuine A2A tasks under one context and total recovery of $5,458.12. The hero plan has a $5,420 appeal and a $38.12 payment dispute. |
| T7 | Mesh tests verify allowlists, cycles, depth, forged lineage and recorded refusal. The fan-out unit test verifies the cap. |
| T8 | The real fixture Audit process restart and PostgreSQL subprocess tests verify checkpoint and lease recovery. The live-mode A2A test verifies the same task resumes from PostgreSQL without a local SQLite file. |
| T9 | Twenty fixture investigations finish while Evidence is parked. The parked tasks and ancestors then complete under their original task IDs. |
| T10 | Tests reject model-supplied amounts, manipulated arithmetic, missing provenance, inflated totals and overlapping mixed-action lines. |
| T11 | Agent controls reject unsupported code changes. Independent enforcement at the live backend remains a Person 1 dependency. |
| T20 | Mock prompts and tracing calls exclude injected source prose, names, birth dates and addresses in the tested cases. Live trace transport remains unverified. |

### Scenario coverage

| Case | Asserted finding | Finding amount | Proposal recovery | Action and source |
| --- | --- | ---: | ---: | --- |
| S01 | Improper denial | $100.00 | $100.00 | Appeal with authorization letter. |
| S02 | Lab billing error | $100.00 | $100.00 | Corrected claim with supported requisition diagnosis. |
| S03 | Underpayment | $38.12 | $38.12 | Payment dispute with remittance citation and contract workings. |
| S04 | Lab billing error and coding edit | $100.00 | $100.00 | Corrected claim with distinct-specimen evidence and a PTP pair. |
| S05 | Lab billing error | $100.00 | $100.00 | Corrected claim with repeat-test evidence and two collection times. |
| S06 | Improper denial | $100.00 | $100.00 | Appeal citing the timely submission receipt. |
| S07 | Eligibility issue | $75.00 | $75.00 | Bill the other payer using alternate coverage evidence and alternate-payer workings. |
| S08 | Coding edit | $0.00 | $0.00 | Accept unsupported MUE denial. |
| D01 | Eligibility issue | $0.00 | $0.00 | Accept terminated coverage denial. |
| D02 | Lab billing error | $0.00 | $0.00 | Accept duplicate denial with remittance reference. |
| D03 | Correct denial | $0.00 | $0.00 | Accept because the proposed diagnosis is absent from the requisition. |
| D04 | Improper denial | $100.00 | $0.00 | Accept after the filing deadline despite authorization evidence. |
| D05 | No screen finding | $0.00 | — | Correctly paid contract line is not flagged. |
| Hero | Improper denial and underpayment | $5,420.00 and $38.12 | $5,458.12 | A $5,420 appeal and a $38.12 payment dispute, with distinct lines and cited sources in the mixed-action plan. |

Scenario tests check line IDs, finding kind, amounts, proposal totals and cited source offsets where applicable. Additional cases cover signed-ABN patient billing, escalation on a remittance mismatch and requesting missing information. A corrective hero proposal retains the verified authorization finding byte for byte and reruns Audit on the metabolic line only.


### Controls and benchmark boundary

| Controls | Person 2 verification |
| --- | --- |
| P-001 | Decimal contract and remittance workings, source provenance and proposal totals. |
| P-002, P-003, P-005 | Proposal-only execution and manager-approval guidance. Submission and role enforcement belong to the backend and independent review. |
| P-004 | Expired-window decoy yields no recovery. Deadlines and priority originate in the authoritative case inputs. |
| P-006, P-013 | Source-bound correction and modifier checks, including documented diagnosis coverage and repeat-test timing. |
| P-007 | Deterministic admission IDs, duplicate-billing checks and line-level deduplication. |
| P-008 | Evidence hashes and source offsets plus independent policy ID, section, payer, date, CPT, CARC and finding applicability checks. |
| P-009 | Unresolved high-severity concerns require independent review. |
| P-010, P-011, P-012 | Bounded tool selection, allowlisted learning hints, and patient/source privacy checks. |
| P-014 | Corrective attempts 2 and 3, durable duplicate-attempt protection and scoped reruns that preserve previously verified findings. |

No held-out investigation precision or recall was measured. Person 3's labeled benchmark dataset
and evaluator are absent. The earlier Claims API latency benchmark measures a separate system dimension.

## D. Final I1–I12 completion matrix

| Requirement | Implementation and verification | External boundary |
| --- | --- | --- |
| I1 Services | Seven configured A2A 1.x services. Fixture mesh, SDK cards and JSON-RPC verified. | Production deployment. |
| I2 Runtime | Atomic PostgreSQL admission, checkpoint and lease fencing, completion with durable outbox, ordered and fenced acknowledgments. SQLite fixture implementation retained. | Deployed DB role and production receiving services. |
| I3 Delegation | Real A2A fan-out and park/resume, guards and scoped corrective delegation. | Live domain trace and audit sinks. |
| I4 Provider | Bounded native tool calls, validated provider decisions and stable trace IDs. Mocked provider/trace verification. | OpenAI and Langfuse credentials. |
| I5 Tool loop | Typed responses for 17 investigation tools, selected Evidence retrieval and spans, deterministic required checks. | Authoritative missing Claims API tools. |
| I6 Context | Safe local guidance, active publication adapter and scoped memory hints. Mocks cover privacy, scope and instructions. | Person 3 publication and vector retrieval. |
| I7 Fixture | Offline SQLite mode, seven real A2A processes, complete scenario matrix and recovery checks. | Held-out benchmark dataset. |
| I8 Coverage | Source-backed authorization, diagnosis and coverage findings, with independent authoritative policy validation. | Person 1 catalog and policy/tool response shape. |
| I9 Audit | Decimal reimbursement and discrepancies against claim/remit records. Process restart verified in fixture mode; live PostgreSQL runtime separately verified. | Real effective-date contract/rate endpoints. |
| I10 Evidence | Model-selected document/span retrieval, content verification, correction evidence and documentation resumption. | Authoritative packet and document desk. |
| I11 Resolution | All eight actions verified. Mixed line actions use unchanged individual proposal contracts and disjoint recovery. Corrective rerun preserves verified findings. | Publish and review multiple proposals only after owner agreement. |
| I12 Instructions | Versioned local instructions and sourced knowledge for the four investigation agents. | Live publication and benchmark gate. |

## Reproduction

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -e . pytest ruff
python -m pytest -v
python -m ruff check common agents scripts tests/test_mesh.py tests/test_investigation_controls.py tests/test_policy_resolution.py tests/test_postgres_journal.py
```

For PostgreSQL integration tests, provision a disposable UTF-8 database with an `a2a` schema
owned by the test role, export `CLAIMFORGE_TEST_POSTGRES_URL=postgresql://…`, and rerun pytest.
The tests apply the migration to their disposable partitions. For live agent setup, see [the
integration contract](w2-integration.md). Run the offline mesh with
`CLAIMFORGE_MODE=fixture python -m scripts.mesh` and the standalone hero with
`python -m scripts.hero` in a second terminal.
