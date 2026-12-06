"""Isolated ClaimForge verification, audit, benchmark, and learning primitives.

This module intentionally has no imports from the shared ClaimForge runtime. It can
be integrated behind the existing A2A stubs after the team agrees on that boundary.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Iterable
from uuid import uuid4

_DOC_REF = re.compile(r"^((?:DOC|CON|POL)-[A-Za-z0-9_-]+)#p(\d+):(\d+)-(\d+)$")
_CITATION = re.compile(r"(?:(?:DOC|CON|POL)-[A-Za-z0-9_-]+|POL-[A-Za-z0-9_-]+)#[A-Za-z0-9_.:-]+")
_ALLOWED_SCOPE = frozenset({"payer_id", "cpt", "carc", "skill"})
_ALLOWED_SOURCES = frozenset({"validator", "human", "payer_outcome"})
_MODIFIER_SUPPORT = {"59": "distinct_specimen", "91": "repeat_test"}


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def _canonical_value(value: Any) -> Any:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _canonical_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_canonical_value(item) for item in value]
    return value


def canonical_json(value: dict[str, Any]) -> str:
    return json.dumps(_canonical_value(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def stable_id(*parts: str) -> str:
    return hashlib.sha256(":".join(parts).encode("utf-8")).hexdigest()[:32]


def _citations(text: str) -> set[str]:
    return {item.rstrip(".,;!?") for item in _CITATION.findall(text)}


@dataclass(frozen=True)
class Check:
    check_id: str
    name: str
    ok: bool
    severity: str = "hard"
    expected: Any = None
    actual: Any = None


@dataclass(frozen=True)
class Concern:
    concern_id: str
    type: str
    severity: str
    claim: str
    counter_evidence_refs: tuple[str, ...] = ()
    requested_investigation: str | None = None


@dataclass(frozen=True)
class Finding:
    finding_id: str
    claim_line_id: str
    kind: str
    amount_usd: Decimal = Decimal("0")
    evidence_refs: tuple[str, ...] = ()
    policy_refs: tuple[str, ...] = ()
    workings: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    case_id: str
    action: str
    claim_line_ids: tuple[str, ...]
    expected_recovery_usd: Decimal
    finding_ids: tuple[str, ...]
    draft: dict[str, Any] | None = None
    filing_deadline: date | None = None
    confidence: float = 1.0
    attempt: int = 1


@dataclass(frozen=True)
class Verification:
    verification_id: str
    proposal_id: str
    verdict: str
    checks: tuple[Check, ...]
    concerns_checked: tuple[dict[str, Any], ...] = ()
    unresolved_concerns: tuple[str, ...] = ()
    notes: str = ""


@dataclass(frozen=True)
class Critique:
    critique_id: str
    proposal_id: str
    concerns: tuple[Concern, ...]
    recommended_next: tuple[str, ...] = ()


class Critic:
    """Produces typed concerns only; it never assigns the final verdict."""

    def review(self, proposal: Proposal, findings: Iterable[Finding],
               as_of: date) -> Critique:
        items = list(findings)
        by_id = {item.finding_id: item for item in items}
        supporting = [by_id[item] for item in proposal.finding_ids if item in by_id]
        concerns: list[Concern] = []
        if len(supporting) != len(proposal.finding_ids) or not supporting:
            concerns.append(Concern(
                stable_id(proposal.proposal_id, "missing-findings"), "unsupported_assumption", "high",
                "The proposal references missing findings or has no supporting findings.",
                requested_investigation="Reconcile proposal finding ids with persisted findings.",
            ))

        false_denials = [item for item in supporting if item.kind == "correct_denial"]
        if false_denials and proposal.action in {"appeal", "corrected_claim", "payment_dispute"}:
            concerns.append(Concern(
                stable_id(proposal.proposal_id, "correct-denial"), "contradictory_evidence", "high",
                "The proposal seeks recovery for a finding marked as a correct denial.",
                tuple(ref for item in false_denials for ref in item.evidence_refs),
                "Recheck the denial against source records and applicable policy.",
            ))

        amount_by_line: dict[str, Decimal] = {}
        eligible = {
            "appeal": {"improper_denial", "underpayment"},
            "payment_dispute": {"underpayment"},
            "corrected_claim": {"improper_denial", "underpayment", "lab_billing_error"},
            "bill_secondary": {"eligibility_issue"},
        }.get(proposal.action, set())
        delta = (proposal.draft or {}).get("delta", [])
        corrected_lines = {item.get("claim_line_id") for item in delta if isinstance(item, dict)}
        for item in supporting:
            if item.kind in eligible and (proposal.action != "corrected_claim" or
                                          item.claim_line_id in corrected_lines):
                amount_by_line[item.claim_line_id] = max(
                    amount_by_line.get(item.claim_line_id, Decimal("0")), item.amount_usd)
        expected = sum(amount_by_line.values(), Decimal("0"))
        if expected != proposal.expected_recovery_usd:
            concerns.append(Concern(
                stable_id(proposal.proposal_id, "recovery-total"), "calculation_error", "high",
                f"Proposal recovery is {proposal.expected_recovery_usd}; findings total {expected}.",
                requested_investigation="Recalculate the eligible per-line recovery total.",
            ))

        for item in supporting:
            year = item.workings.get("rate_year")
            service_date = item.workings.get("dos")
            if year is not None and service_date and str(year) != str(service_date)[:4]:
                concerns.append(Concern(
                    stable_id(proposal.proposal_id, item.finding_id, "rate-year"),
                    "calculation_error", "high",
                    "A fee schedule year in the payment workings differs from the service year.",
                    item.evidence_refs,
                    "Recompute using the fee schedule effective on the date of service.",
                ))

        if proposal.filing_deadline and proposal.filing_deadline < as_of:
            concerns.append(Concern(
                stable_id(proposal.proposal_id, "deadline"), "deadline_risk", "high",
                "The filing deadline has passed as of the case evaluation date.",
                requested_investigation="Confirm the payer deadline and current case date.",
            ))

        refs = {ref for item in supporting for ref in (*item.evidence_refs, *item.policy_refs)}
        if proposal.action in {"appeal", "payment_dispute"}:
            content = (proposal.draft or {}).get("content", "")
            cited = _citations(content)
            if refs != cited:
                concerns.append(Concern(
                    stable_id(proposal.proposal_id, "draft-citations"), "unsupported_assumption", "medium",
                    "Appeal citations do not exactly match the supporting findings.",
                    tuple(sorted(refs)),
                    "Compare draft citations with the evidence and policy references.",
                ))
        return Critique(
            critique_id=stable_id(proposal.proposal_id, "critique"),
            proposal_id=proposal.proposal_id,
            concerns=tuple(concerns),
            recommended_next=("resolution.reinvestigate_case",)
            if any(item.severity == "high" for item in concerns) else (),
        )


class Validator:
    """Checks proposals using only the supplied source-record snapshot and deterministic values."""

    def verify(self, proposal: Proposal, findings: Iterable[Finding], sources: dict[str, Any],
               *, as_of: date, concerns: Iterable[Concern] = (),
               model_review: Callable[[Proposal, list[Finding]], bool | None] | None = None) -> Verification:
        items = list(findings)
        by_id = {item.finding_id: item for item in items}
        supporting = [by_id[item] for item in proposal.finding_ids if item in by_id]
        checks: list[Check] = []

        checks.append(Check("V-01", "Proposal findings resolve",
                            len(supporting) == len(proposal.finding_ids) and bool(supporting),
                            expected=len(proposal.finding_ids), actual=len(supporting)))
        recomputed = sources.get("recomputed_lines", {})
        for finding in supporting:
            if finding.kind not in {"underpayment", "overpayment"}:
                support = sources.get("denial_support", {}).get(finding.claim_line_id)
                if finding.kind == "improper_denial" and support is not None:
                    valid = bool(support.get("supported"))
                    if "amount_usd" in support:
                        valid = valid and finding.amount_usd == _decimal(support["amount_usd"])
                    checks.append(Check(
                        f"V-01:{finding.claim_line_id}", f"Improper denial is supported by {support['basis']}",
                        valid, expected=f"stored {support['basis']} record that predates the denial",
                        actual=support))
                elif finding.kind == "improper_denial":
                    authorization = sources.get("authorizations", {}).get(finding.claim_line_id, {})
                    valid = bool(authorization.get("on_file") and authorization.get("valid_on_dos"))
                    if "amount_usd" in authorization:
                        valid = valid and finding.amount_usd == _decimal(authorization["amount_usd"])
                    checks.append(Check(
                        f"V-01:{finding.claim_line_id}", "Improper denial has valid authorization",
                        valid, expected="authorization on file and valid on service date",
                        actual=authorization,
                    ))
                continue
            actual = recomputed.get(finding.claim_line_id)
            matches = bool(actual) and actual.get("kind") == finding.kind and \
                _decimal(actual.get("amount_usd")) == finding.amount_usd
            checks.append(Check(
                f"V-01:{finding.claim_line_id}", "Finding matches independent reimbursement recomputation",
                matches, expected={"kind": finding.kind, "amount_usd": str(finding.amount_usd)},
                actual=actual,
            ))

        eligible = {
            "appeal": {"improper_denial", "underpayment"},
            "payment_dispute": {"underpayment"},
            "corrected_claim": {"improper_denial", "underpayment", "lab_billing_error"},
            "bill_secondary": {"eligibility_issue"},
        }.get(proposal.action, set())
        delta = (proposal.draft or {}).get("delta", [])
        changed_lines = {item.get("claim_line_id") for item in delta if isinstance(item, dict)}
        by_line: dict[str, Decimal] = {}
        for finding in supporting:
            if finding.kind in eligible and (proposal.action != "corrected_claim" or
                                             finding.claim_line_id in changed_lines):
                by_line[finding.claim_line_id] = max(
                    by_line.get(finding.claim_line_id, Decimal("0")), finding.amount_usd)
        total = sum(by_line.values(), Decimal("0"))
        checks.append(Check("V-02", "Expected recovery equals eligible finding total",
                            total == proposal.expected_recovery_usd,
                            expected=str(total), actual=str(proposal.expected_recovery_usd)))

        documents = sources.get("documents", {})
        hash_by_ref = dict(sources.get("evidence_hashes", {}))
        evidence_results = []
        findings_without_evidence = []
        for finding in supporting:
            if not finding.evidence_refs:
                findings_without_evidence.append(finding.finding_id)
            hash_by_ref.update(finding.workings.get("content_hashes", {}))
            for ref in finding.evidence_refs:
                match = _DOC_REF.fullmatch(ref)
                if not match:
                    evidence_results.append((ref, False))
                    continue
                doc_id, page, start, end = match.groups()
                document = documents.get(doc_id)
                text = document.get("text", "") if document else ""
                expected_hash = hash_by_ref.get(ref)
                actual_hash = hashlib.sha256(text.encode("utf-8")).hexdigest() if document else None
                valid = (document is not None and int(page) > 0 and
                         0 <= int(start) < int(end) <= len(text) and
                         expected_hash is not None and expected_hash == actual_hash)
                evidence_results.append((ref, valid))
        checks.append(Check("V-03", "Evidence references resolve and match source hashes",
                            not findings_without_evidence and all(ok for _, ok in evidence_results),
                            expected="every finding has citations with matching content hashes",
                            actual={
                                "invalid_refs": [ref for ref, ok in evidence_results if not ok],
                                "findings_without_evidence": findings_without_evidence,
                            }))

        policies = sources.get("policies", {})
        policy_results = []
        line_codes = {item["claim_line_id"]: item for item in sources.get("claim_lines", [])}
        for finding in supporting:
            line = line_codes.get(finding.claim_line_id, {})
            for ref in finding.policy_refs:
                policy = policies.get(ref)
                applies = bool(policy) and policy.get("payer_id") == sources.get("payer_id") and \
                    (not policy.get("cpt") or policy["cpt"] == line.get("cpt")) and \
                    (not policy.get("effective_from") or policy["effective_from"] <= str(sources.get("dos", ""))) and \
                    (not policy.get("effective_to") or policy["effective_to"] >= str(sources.get("dos", "")))
                policy_results.append((ref, applies))
        checks.append(Check("V-04", "Policy references resolve and apply to the case",
                            all(ok for _, ok in policy_results),
                            expected="applicable provisions", actual=[ref for ref, ok in policy_results if not ok]))

        action_ok = not (
            proposal.action in {"appeal", "corrected_claim", "payment_dispute"} and
            any(item.kind == "correct_denial" for item in supporting)
        )
        checks.append(Check("V-05", "Action is consistent with findings", action_ok))
        deadline_ok = proposal.filing_deadline is None or proposal.filing_deadline >= as_of
        checks.append(Check("V-06", "Filing deadline has not passed", deadline_ok,
                            expected=str(proposal.filing_deadline), actual=str(as_of)))

        valid_evidence = {ref for item in supporting for ref in item.evidence_refs}
        valid_evidence.update(sources.get("evidence_refs", []))
        supported_deltas = []
        for item in delta:
            supported = (isinstance(item, dict) and item.get("evidence_ref") in valid_evidence)
            if supported and item.get("field") == "modifier":
                supported = _MODIFIER_SUPPORT.get(str(item.get("value"))) == item.get("support")
            supported_deltas.append(supported)
        correction_ok = proposal.action != "corrected_claim" or (
            bool(delta) and all(supported_deltas)
        )
        checks.append(Check("V-07", "Corrected-claim changes are evidence supported", correction_ok,
                            expected="evidence-backed deltas", actual=supported_deltas))

        duplicates = set(sources.get("duplicate_line_ids", []))
        duplicate_ok = not (proposal.action in {"appeal", "corrected_claim", "payment_dispute"} and
                            duplicates.intersection(proposal.claim_line_ids))
        checks.append(Check("V-08", "No duplicate submission exists", duplicate_ok,
                            actual=sorted(duplicates.intersection(proposal.claim_line_ids))))

        cited_refs = {ref for item in supporting for ref in (*item.evidence_refs, *item.policy_refs)}
        draft_text = (proposal.draft or {}).get("content", "")
        draft_refs = _citations(draft_text)
        citations_ok = proposal.action not in {"appeal", "payment_dispute"} or cited_refs == draft_refs
        checks.append(Check("V-09", "Appeal draft cites exactly the supporting findings", citations_ok,
                            expected=sorted(cited_refs), actual=sorted(draft_refs)))
        model_review_ok = model_review is not None and model_review(proposal, supporting) is True
        checks.append(Check("V-02-MODEL", "Independent model review supports the proposal",
                            model_review_ok, "soft",
                            expected="explicitly supported", actual=model_review_ok))
        checks.append(Check("V-10", "Confidence is sufficient", proposal.confidence >= .5, "soft",
                            expected=">= 0.5", actual=proposal.confidence))
        if proposal.expected_recovery_usd > Decimal("5000"):
            checks.append(Check("P-003", "High-value proposal requires human review", False, "soft",
                                expected="manager approval", actual=str(proposal.expected_recovery_usd)))

        concern_checks = []
        unresolved = []
        concerns_list = list(concerns)
        for concern in concerns_list:
            if concern.type == "calculation_error":
                upheld = any(not item.ok and item.check_id.startswith("V-01") for item in checks)
                concern_checks.append({
                    "concern_id": concern.concern_id,
                    "upheld": upheld,
                    "reason": "Independent recomputation " + ("confirmed" if upheld else "did not confirm") +
                              " the concern.",
                })
            elif concern.type in {"contradictory_evidence", "overlooked_policy"}:
                known = {ref for item in supporting for ref in (*item.evidence_refs, *item.policy_refs)}
                if set(concern.counter_evidence_refs).issubset(known):
                    concern_checks.append({
                        "concern_id": concern.concern_id, "upheld": False,
                        "reason": "Counter-evidence references are present in the source-backed findings.",
                    })
                else:
                    unresolved.append(concern.concern_id)
            else:
                unresolved.append(concern.concern_id)

        hard_failed = any(not item.ok and item.severity == "hard" for item in checks)
        soft_failed = any(not item.ok and item.severity == "soft" for item in checks)
        upheld = [item for item in concern_checks if item["upheld"]]
        if hard_failed:
            verdict = "rejected"
        elif soft_failed or unresolved or upheld or any(
            concern.severity == "high" and any(
                check["concern_id"] == concern.concern_id and check["upheld"] for check in concern_checks
            ) for concern in concerns_list
        ):
            verdict = "needs_review"
        else:
            verdict = "verified"
        notes = "Unresolved concerns: " + ", ".join(unresolved) if unresolved else ""
        return Verification(
            stable_id(proposal.proposal_id, "verification"), proposal.proposal_id, verdict,
            tuple(checks), tuple(concern_checks), tuple(unresolved), notes,
        )


class AuditChain:
    """Append-only SQLite audit chain with per-case serialization and tamper checks."""

    _guard = threading.Lock()
    _case_locks: dict[tuple[str, str], threading.Lock] = {}

    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS audit_events (
                    case_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    event_id TEXT NOT NULL UNIQUE,
                    event_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    hash TEXT NOT NULL,
                    PRIMARY KEY (case_id, sequence),
                    UNIQUE (case_id, prev_hash)
                )
            """)

    def append(self, case_id: str, event: dict[str, Any]) -> dict[str, Any]:
        if not case_id:
            raise ValueError("case_id is required")
        with self._guard:
            lock = self._case_locks.setdefault((self.path, case_id), threading.Lock())
        with lock, closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT sequence, hash FROM audit_events WHERE case_id=? ORDER BY sequence DESC LIMIT 1",
                (case_id,),
            ).fetchone()
            fields = _canonical_value(dict(event))
            fields.pop("hash", None)
            fields.pop("prev_hash", None)
            fields.setdefault("case_id", case_id)
            fields.setdefault("event_id", uuid4().hex)
            fields.setdefault("ts", datetime.now(timezone.utc))
            if fields["case_id"] != case_id:
                raise ValueError("Event belongs to a different case")
            previous_hash = previous["hash"] if previous else ""
            encoded = canonical_json(fields)
            digest = hashlib.sha256(previous_hash.encode("utf-8") + encoded.encode("utf-8")).hexdigest()
            seq = previous["sequence"] + 1 if previous else 1
            db.execute(
                """INSERT INTO audit_events(case_id, sequence, event_id, event_json, prev_hash, hash)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (case_id, seq, fields["event_id"], encoded, previous_hash, digest),
            )
            return {**fields, "prev_hash": previous_hash, "hash": digest}

    def verify(self, case_id: str) -> dict[str, Any]:
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            rows = db.execute(
                """SELECT sequence, event_id, event_json, prev_hash, hash FROM audit_events
                   WHERE case_id=? ORDER BY sequence""",
                (case_id,),
            ).fetchall()
            fork = db.execute(
                """SELECT prev_hash FROM audit_events WHERE case_id=? GROUP BY prev_hash
                   HAVING COUNT(*) > 1 LIMIT 1""",
                (case_id,),
            ).fetchone()
        previous_hash = ""
        for expected_sequence, row in enumerate(rows, 1):
            seq, event_id, event_json, stored_previous, stored_hash = row
            if seq != expected_sequence:
                return {"valid": False, "first_bad_event": event_id, "reason": "missing sequence link"}
            if stored_previous != previous_hash:
                return {"valid": False, "first_bad_event": event_id, "reason": "previous-hash mismatch"}
            actual_hash = hashlib.sha256(
                previous_hash.encode("utf-8") + event_json.encode("utf-8")
            ).hexdigest()
            if actual_hash != stored_hash:
                return {"valid": False, "first_bad_event": event_id, "reason": "event hash mismatch"}
            previous_hash = stored_hash
        if fork:
            return {"valid": False, "first_bad_event": None, "reason": "fork detected"}
        return {"valid": True, "first_bad_event": None, "reason": None, "events": len(rows)}


class LearningStore:
    """Validated, scoped lessons plus benchmark-gated instruction history."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS lessons (
                    lesson_id TEXT PRIMARY KEY,
                    source_event_id TEXT NOT NULL,
                    agent TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    text TEXT NOT NULL,
                    source TEXT NOT NULL,
                    evidence_refs TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(source_event_id, agent, scope)
                );
                CREATE TABLE IF NOT EXISTS instruction_versions (
                    agent TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    instructions TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    benchmark_run_id TEXT,
                    reverts_version INTEGER,
                    active INTEGER NOT NULL,
                    PRIMARY KEY(agent, version)
                );
                CREATE TABLE IF NOT EXISTS benchmark_runs (
                    run_id TEXT PRIMARY KEY,
                    agent TEXT NOT NULL,
                    base_version INTEGER NOT NULL,
                    candidate_version INTEGER,
                    metrics_json TEXT NOT NULL,
                    accepted INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)

    def record_lesson(self, *, source_event_id: str, agent: str, scope: dict[str, str],
                      text: str, source: str, evidence_refs: Iterable[str] = (),
                      confirmed: bool = False) -> bool:
        if not confirmed or source not in _ALLOWED_SOURCES:
            return False
        if not source_event_id or not agent or not text.strip():
            raise ValueError("Confirmed lessons require event id, agent, and text")
        if set(scope) - _ALLOWED_SCOPE:
            raise ValueError("Only payer, CPT, CARC, and skill scopes are allowed")
        normalized_scope = canonical_json(scope)
        lesson_id = stable_id(source_event_id, agent, normalized_scope)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            inserted = db.execute(
                """INSERT OR IGNORE INTO lessons
                   (lesson_id, source_event_id, agent, scope, text, source, evidence_refs)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (lesson_id, source_event_id, agent, normalized_scope, text.strip(), source,
                 json.dumps(sorted(set(evidence_refs)))),
            ).rowcount
        return bool(inserted)

    def recall(self, agent: str, context: dict[str, str], limit: int = 5) -> list[dict[str, Any]]:
        if set(context) - _ALLOWED_SCOPE:
            raise ValueError("Memory lookup contains an unsupported scope")
        if not 1 <= limit <= 20:
            raise ValueError("Memory limit must be 1..20")
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            rows = db.execute(
                "SELECT lesson_id, scope, text, source, evidence_refs FROM lessons "
                "WHERE agent=? ORDER BY created_at DESC, lesson_id LIMIT 1000",
                (agent,),
            ).fetchall()
        memories = []
        for lesson_id, encoded_scope, text, source, refs in rows:
            scope = json.loads(encoded_scope)
            if all(key in context and str(context[key]) == str(value) for key, value in scope.items()):
                memories.append({
                    "memory_id": lesson_id, "scope": scope, "text": text,
                    "source": source, "evidence_refs": json.loads(refs),
                })
        return memories[:limit]

    def seed_instructions(self, agent: str, instructions: str):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute(
                """INSERT OR IGNORE INTO instruction_versions
                   (agent, version, instructions, reason, active) VALUES (?, 1, ?, 'baseline', 1)""",
                (agent, instructions),
            )

    def publish_candidate(self, *, agent: str, candidate: str, patch: str, reason: str,
                          baseline: dict[str, float], candidate_metrics: dict[str, float],
                          run_id: str) -> dict[str, Any]:
        validate_instruction_patch(patch, agent=agent)
        required = {"target_errors", "precision", "false_appeal_rate"}
        if not required.issubset(baseline) or not required.issubset(candidate_metrics):
            raise ValueError("Benchmark gate requires target_errors, precision, and false_appeal_rate")
        accepted = (
            candidate_metrics["target_errors"] < baseline["target_errors"] and
            candidate_metrics["precision"] >= baseline["precision"] - .01 and
            candidate_metrics["false_appeal_rate"] <= baseline["false_appeal_rate"]
        )
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT MAX(version), MAX(CASE WHEN active=1 THEN version END) "
                "FROM instruction_versions WHERE agent=?",
                (agent,),
            ).fetchone()
            current = row[1]
            if current is None:
                raise ValueError("Seed the agent's baseline instructions before publishing")
            active = db.execute(
                "SELECT instructions FROM instruction_versions WHERE agent=? AND version=?",
                (agent, current),
            ).fetchone()
            applied_candidate = apply_instruction_patch(active[0], patch, agent=agent)
            if candidate != applied_candidate:
                raise ValueError("Candidate instructions do not match the supplied unified diff")
            version = row[0] + 1
            db.execute(
                """INSERT INTO benchmark_runs
                   (run_id, agent, base_version, candidate_version, metrics_json, accepted)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (run_id, agent, current, version if accepted else None,
                 json.dumps({"baseline": baseline, "candidate": candidate_metrics}, sort_keys=True),
                 int(accepted)),
            )
            if accepted:
                db.execute("UPDATE instruction_versions SET active=0 WHERE agent=? AND active=1", (agent,))
                db.execute(
                    """INSERT INTO instruction_versions
                       (agent, version, instructions, reason, benchmark_run_id, active)
                       VALUES (?, ?, ?, ?, ?, 1)""",
                    (agent, version, candidate, reason, run_id),
                )
        return {"accepted": accepted, "version": version if accepted else current, "run_id": run_id}

    def rollback(self, agent: str, version: int, reason: str):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT instructions, version FROM instruction_versions WHERE agent=? AND version=?",
                (agent, version),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown instruction version {agent}:{version}")
            latest = db.execute(
                "SELECT COALESCE(MAX(version), 0) FROM instruction_versions WHERE agent=?", (agent,)
            ).fetchone()[0]
            new_version = latest + 1
            db.execute("UPDATE instruction_versions SET active=0 WHERE agent=? AND active=1", (agent,))
            db.execute(
                """INSERT INTO instruction_versions
                   (agent, version, instructions, reason, reverts_version, active)
                   VALUES (?, ?, ?, ?, ?, 1)""",
                (agent, new_version, row[0], reason, row[1]),
            )
            return new_version


def review_proposal(proposal: Proposal, findings: Iterable[Finding], sources: dict[str, Any],
                    *, as_of: date,
                    model_review: Callable[[Proposal, list[Finding]], bool | None] | None = None
                    ) -> tuple[Critique, Verification]:
    """Run the independent Critic and Validator against the same immutable proposal."""
    items = list(findings)
    critique = Critic().review(proposal, items, as_of)
    verification = Validator().verify(
        proposal, items, sources, as_of=as_of, concerns=critique.concerns,
        model_review=model_review,
    )
    return critique, verification


@dataclass(frozen=True)
class BenchmarkResult:
    total_corrupted: int
    caught: int
    false_rejections: int
    total_clean: int
    catch_rate: float
    false_rejection_rate: float


def score_validator(cases: Iterable[tuple[bool, str]]) -> BenchmarkResult:
    """Score (is_corrupted, verdict) pairs; answer keys stay with the evaluator."""
    outcomes = list(cases)
    corrupted = [verdict for is_corrupted, verdict in outcomes if is_corrupted]
    clean = [verdict for is_corrupted, verdict in outcomes if not is_corrupted]
    caught = sum(verdict in {"rejected", "needs_review"} for verdict in corrupted)
    false_rejected = sum(verdict == "rejected" for verdict in clean)
    return BenchmarkResult(
        total_corrupted=len(corrupted), caught=caught, false_rejections=false_rejected,
        total_clean=len(clean),
        catch_rate=caught / len(corrupted) if corrupted else 0.0,
        false_rejection_rate=false_rejected / len(clean) if clean else 0.0,
    )


def validate_instruction_patch(patch: str, *, agent: str | None = None) -> None:
    """Reject patches that target anything except an agent's instructions.md."""
    targets = []
    for line in patch.splitlines():
        if line.startswith("--- ") or line.startswith("+++ "):
            target = line[4:].split("\t", 1)[0].strip()
            if target != "/dev/null":
                target = target.removeprefix("a/").removeprefix("b/")
                targets.append(target.replace("\\", "/"))
    allowed = {f"agents/{agent}/instructions.md"} if agent else {"instructions.md"}
    if not targets or set(targets) != allowed:
        raise ValueError("Instruction patches may only modify instructions.md")


def apply_instruction_patch(original: str, patch: str, *, agent: str) -> str:
    """Apply a validated unified diff to exactly one agent instruction file."""
    validate_instruction_patch(patch, agent=agent)
    patch_lines = patch.splitlines(keepends=True)
    hunk_pattern = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
    hunks = []
    index = 0
    while index < len(patch_lines):
        header = hunk_pattern.match(patch_lines[index])
        if not header:
            index += 1
            continue
        old_start = int(header.group(1))
        old_count = int(header.group(2) or 1)
        body = []
        index += 1
        while index < len(patch_lines) and not patch_lines[index].startswith("@@ "):
            line = patch_lines[index]
            if line.startswith((" ", "+", "-", "\\")):
                body.append(line)
            elif line.strip():
                raise ValueError("Malformed unified diff hunk")
            index += 1
        hunks.append((old_start, old_count, body))
    if not hunks:
        raise ValueError("Instruction patch contains no unified diff hunks")

    source = original.splitlines(keepends=True)
    output = []
    cursor = 0
    for old_start, old_count, body in hunks:
        target = old_start - 1 if old_count else old_start
        if target < cursor or target > len(source):
            raise ValueError("Instruction patch hunk has an invalid source offset")
        output.extend(source[cursor:target])
        cursor = target
        consumed = 0
        for line in body:
            prefix, content = line[0], line[1:]
            if prefix == "\\":
                continue
            if prefix == " ":
                if cursor >= len(source) or source[cursor] != content:
                    raise ValueError("Instruction patch context does not match the active version")
                output.append(source[cursor])
                cursor += 1
                consumed += 1
            elif prefix == "-":
                if cursor >= len(source) or source[cursor] != content:
                    raise ValueError("Instruction patch removal does not match the active version")
                cursor += 1
                consumed += 1
            else:
                output.append(content)
        if consumed != old_count:
            raise ValueError("Instruction patch hunk line count is inconsistent")
    output.extend(source[cursor:])
    return "".join(output)


def split_by_group(cases: Iterable[dict[str, Any]], *, group_field="group_id",
                   held_out_fraction=.2) -> dict[str, list[dict[str, Any]]]:
    """Keep related cases together in a reproducible train/held-out split."""
    if not 0 < held_out_fraction < 1:
        raise ValueError("held_out_fraction must be between zero and one")
    result = {"train": [], "held_out": []}
    threshold = int(held_out_fraction * (2**32))
    for case in cases:
        group = str(case.get(group_field, case.get("case_id", "")))
        if not group:
            raise ValueError(f"Benchmark case is missing {group_field}")
        bucket = int(hashlib.sha256(group.encode("utf-8")).hexdigest()[:8], 16)
        result["held_out" if bucket < threshold else "train"].append(case)
    return result


def classify_root_cause(event: dict[str, Any]) -> str:
    """Normalize confirmed feedback into a bounded root-cause label."""
    candidates = " ".join(str(event.get(key, "")) for key in ("root_cause", "detail", "reason")).casefold()
    rules = (
        ("wrong_rate_table", ("fee schedule", "rate table", "wrong year", "contract rate")),
        ("missed_document", ("missing document", "authorization letter", "requisition")),
        ("misread_policy", ("policy", "coverage provision", "exclusion")),
        ("wrong_action", ("wrong action", "appeal a correct denial")),
        ("modifier_logic", ("modifier", "repeat test", "distinct specimen")),
        ("deadline_error", ("deadline", "timely filing", "appeal window")),
    )
    return next((label for label, terms in rules if any(term in candidates for term in terms)),
                "other_confirmed_error")


def recovery_likelihood_priors(outcomes: Iterable[dict[str, Any]]) -> dict[tuple[str, str], float]:
    """Return smoothed payer/rule overturn priors; this does not change screening rules."""
    counts: dict[tuple[str, str], list[int]] = {}
    for outcome in outcomes:
        payer, rule = outcome.get("payer_id"), outcome.get("rule_id")
        if not payer or not rule or outcome.get("decided") is not True:
            continue
        key = (str(payer), str(rule))
        accepted, total = counts.get(key, [0, 0])
        counts[key] = [accepted + int(outcome.get("overturned") is True), total + 1]
    return {key: (overturned + 1) / (total + 2)
            for key, (overturned, total) in counts.items()}
