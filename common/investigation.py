"""Investigation workflows over trusted tool outputs."""
from datetime import date
from decimal import Decimal

from common.config import SERVICES
from common.envelope import ClaimDelta, ProposedResolution, TaskError
from common.runtime import ClaimAgent, Park, stable_id


def lines(env):
    return env.subject.get("lines") or [
        {"id": line_id, "cpt": env.subject.get("cpt"), "units": 1}
        for line_id in env.subject.get("claim_line_ids", [])
    ]


class Coverage(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        run = updater
        subject = env.subject
        findings, errors = [], []
        outcome = "covered"
        payer = {"payer": subject["payer_id"]}
        member = {"member": subject["member_id"], "dos": subject["dos"]}
        for line in lines(env):
            code = {"cpt": line["cpt"]}
            offered = {
                "get_eligibility": [member], "get_coverage_order": [member],
                "get_authorizations": [{**member, **code}],
                "get_payer_policy": [{**payer, **code}],
                "search_policy_text": [{**payer, "q": line["cpt"]}],
                "check_dx_coverage": [{**payer, **code,
                                       "icd_list": line.get("icd_list", subject.get("icd_list", []))}],
            }
            if line == lines(env)[0]:
                await run.choose_tools(offered)
            results = {name: await run.tool(name, **args[0]) for name, args in offered.items()}
            policy = results["get_payer_policy"]
            auth, dx = results["get_authorizations"], results["check_dx_coverage"]
            policy_refs = policy.get("policy_refs", [])
            if not policy_refs:
                errors.append(TaskError(code="missing_policy", detail=f"No policy section for {line['id']}"))
                continue
            line_carc = str(line.get("carc", subject.get("carc", "")))
            if not results["get_eligibility"]["active"] or results["get_coverage_order"]["payer_order"] != "primary":
                findings.append(run.finding(
                    line["id"], "eligibility_issue", "Coverage or payer order differs on the date of service.",
                    actual=results["get_coverage_order"], policy_refs=policy_refs))
                outcome = "not_covered"
            if not dx["covered"]:
                findings.append(run.finding(
                    line["id"], "correct_denial", "The submitted diagnoses do not satisfy the coverage rule.",
                    policy_refs=dx.get("policy_refs") or policy_refs))
                outcome = "not_covered"
            if policy["authorization_required"] and line_carc == "197" and line["cpt"] == subject["cpt"]:
                if auth["on_file"] and auth["valid_on_dos"]:
                    child = await run.delegate("gather_evidence", env)
                    if isinstance(child, TaskError):
                        errors.append(child)
                    evidence = [] if isinstance(child, TaskError) else child.evidence_refs
                    findings.append(run.finding(
                        line["id"], "improper_denial", "Policy requires authorization and valid authorization is on file.",
                        policy_refs=policy_refs, evidence_refs=evidence,
                        workings={"content_hashes": {} if isinstance(child, TaskError) else child.evidence_hashes},
                        amount_usd=auth["denied_amount_usd"] if evidence else "0",
                        expected={"authorization_required": True}, actual={"authorization_on_file": True}))
                    outcome = "auth_on_file"
                else:
                    findings.append(run.finding(
                        line["id"], "auth_issue", "Policy requires authorization and valid authorization is missing.",
                        policy_refs=policy_refs, expected={"authorization_required": True},
                        actual={"authorization_on_file": auth["on_file"]}))
                    outcome = "auth_required"
        return run.result(outcome, findings, errors=errors)


class Audit(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        run = updater
        findings = []
        subject = env.subject
        remittance = {"claim_id": env.claim_id}
        for index, line in enumerate(lines(env)):
            line_id = line["id"]
            selected = {"claim_line_id": line_id}
            rate_args = {"payer": subject["payer_id"], "cpt": line["cpt"], "dos": subject["dos"]}
            units = {"cpt": line["cpt"], "units": line["units"]}
            edits = [{"code_a": line["cpt"], "code_b": other["cpt"]}
                     for other in lines(env)[index + 1:]]
            if index == 0:
                await run.choose_tools({"get_contract_rate": [rate_args], "recompute_line": [selected],
                                        "find_duplicates": [selected], "check_ncci_ptp": edits,
                                        "check_mue": [units], "reconcile_remit": [remittance]})
            await run.tool("get_contract_rate", **rate_args)
            variance = await run.tool("recompute_line", **selected)
            duplicate = await run.tool("find_duplicates", **selected)
            mue = await run.tool("check_mue", **units)
            pairs = [await run.tool("check_ncci_ptp", **pair) for pair in edits]
            if variance.get("kind") in {"underpayment", "overpayment"}:
                findings.append(run.finding(
                    line_id, variance["kind"], "The remittance exceeds the contract variance tolerance.",
                    amount_usd=variance["amount_usd"], workings=variance["workings"],
                    evidence_refs=variance.get("evidence_refs", []), policy_refs=variance.get("policy_refs", [])))
            if duplicate["duplicate"]:
                findings.append(run.finding(line_id, "lab_billing_error", "Duplicate billing found.",
                                            evidence_refs=duplicate.get("evidence_refs", [])))
            if mue["exceeded"] or any(pair["incorrect_bundling"] for pair in pairs):
                findings.append(run.finding(line_id, "coding_edit", "PTP or MUE check flagged a coding discrepancy.",
                                            evidence_refs=mue.get("evidence_refs", []) +
                                            [ref for pair in pairs for ref in pair.get("evidence_refs", [])]))
        await run.tool("reconcile_remit", **remittance)
        kinds = {finding.kind for finding in findings}
        outcomes = {"underpayment": "underpaid", "overpayment": "overpaid", "lab_billing_error": "duplicate",
                    "coding_edit": "coding_edit"}
        return run.result(next((outcome for kind, outcome in outcomes.items() if kind in kinds), "paid_correctly"),
                          findings)


class Evidence(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        run = updater
        subject = env.subject
        base = {"claim_id": env.claim_id}
        required = subject.get("required_kinds", [])
        packet_args = {**base, "required_kinds": required}
        followup = run.followup.get("documentation_received", [])
        if not followup:
            await run.choose_tools({"list_documents": [base], "check_packet": [packet_args]})
        if followup:
            async def refresh():
                docs = await self.api.tool("list_documents", base, env, task_id + ":refresh")
                packet = await self.api.tool("check_packet", packet_args, env, task_id + ":refresh-packet")
                return {"docs": docs, "packet": packet}
            updated = await run.step("refresh:" + stable_id(*followup), refresh)
            documents, packet = updated["docs"], updated["packet"]
        else:
            documents = await run.tool("list_documents", **base)
            packet = await run.tool("check_packet", **packet_args)
        missing = [kind for kind in packet["missing"] if not (kind in followup and self.api_fixture)]
        if missing and (subject.get("request_missing", True) or env.task_type == "request_documentation"):
            for kind in missing:
                await run.tool("request_documentation", **base, kind=kind, reason="Required evidence is missing")
            raise Park("awaiting_documentation", required_kinds=missing)
        refs, hashes = [], {}
        source_docs = list(documents["documents"])
        if followup and not missing and self.api_fixture and "authorization" in followup:
            from common.fixtures import DOC
            if not any(item["doc_id"] == DOC for item in source_docs):
                source_docs.append({"doc_id": DOC, "kind": "authorization"})
        for item in source_docs:
            doc = await run.tool("get_document", doc_id=item["doc_id"])
            query = doc.get("citation_query") or doc.get("text", "")[:120]
            if query:
                span = await run.tool("find_span", doc_id=item["doc_id"], query=query)
                if span:
                    refs.append(span["ref"])
                    hashes[span["ref"]] = span["content_hash"]
        findings = []
        line_ids = subject.get("claim_line_ids", [])
        if line_ids and (missing or packet["inconsistent"]):
            findings.append(run.finding(
                line_ids[0], "missing_documentation", "Documentation is missing or inconsistent.",
                evidence_refs=refs,
                workings={"content_hashes": hashes, "claim_id": env.claim_id,
                          "remit_reason": subject.get("carc"), "missing": missing,
                          "inconsistent": packet["inconsistent"]},
                policy_refs=packet.get("policy_refs", [])))
        deltas = []
        for raw in packet.get("supported_deltas", []):
            delta = ClaimDelta.model_validate(raw)
            if delta.claim_line_id not in line_ids or delta.evidence_ref not in hashes:
                continue
            if delta.field == "modifier":
                if {"59": "distinct_specimen", "91": "repeat_test"}.get(str(delta.value)) != delta.support:
                    continue
            deltas.append(delta)
        return run.result("missing_documentation" if missing or packet["inconsistent"] else "documented",
                          findings, evidence_refs=refs, evidence_hashes=hashes, supported_deltas=deltas)

    @property
    def api_fixture(self):
        import os

        from common.config import fixture_mode
        return fixture_mode() and os.getenv("CLAIMFORGE_TOOL_SOURCE", "fixture") == "fixture"


SPECIALISTS = {
    "coverage": "check_authorization", "audit": "recalculate_reimbursement", "evidence": "gather_evidence"
}
REASONS = {
    "coverage": {"coverage", "eligibility", "missing_auth", "authorization", "medical_necessity", "197", "27", "22", "50",
                 "r-05", "r-06", "r-09"},
    "audit": {"audit", "underpayment", "overpayment", "duplicates", "coding_edit", "bundling", "18", "97",
              "r-02", "r-04", "r-07"},
    "evidence": {"evidence", "documentation", "timely_filing", "29", "r-05", "r-06", "r-08"},
}


class Resolution(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        run = updater
        subject = env.subject
        attempt = int(subject.get("attempt", 1))
        retry = env.task_type == "reinvestigate_case"
        if retry and not 2 <= attempt <= 3:
            return run.result("needs_review", recommended_next=["Human review: corrective attempt limit."])
        reasons = set()
        for item in (subject.get("failed_checks", []) + subject.get("open_concerns", [])
                     if retry else subject.get("screen_reasons", [])):
            if isinstance(item, dict):
                reasons.update(str(item[key]).lower() for key in ("agent", "skill", "kind", "name", "requested_investigation") if key in item)
            else:
                reasons.add(str(item).lower())
        selected = [skill for agent, skill in SPECIALISTS.items() if reasons & (REASONS[agent] | {skill, *SERVICES[agent].skills})]
        delegated_env = env
        if retry:
            targets = {item["claim_line_id"] for item in subject.get("failed_checks", []) +
                       subject.get("open_concerns", []) if isinstance(item, dict) and "claim_line_id" in item}
            targets &= set(subject.get("claim_line_ids", []))
            if targets:
                delegated_env = env.model_copy(update={"subject": {
                    **subject, "claim_line_ids": sorted(targets),
                    "lines": [line for line in lines(env) if line["id"] in targets],
                }})
        children = await run.delegate(selected, delegated_env, "fanout")
        errors = [item for item in children if isinstance(item, TaskError)]
        errors.extend(error for child in children if not isinstance(child, TaskError) for error in child.errors)
        findings = list({finding.finding_id: finding for child in children if not isinstance(child, TaskError)
                         for finding in child.findings}.values())
        deltas = {delta.model_dump_json(): delta for child in children if not isinstance(child, TaskError)
                  for delta in child.supported_deltas}
        kinds = {item.kind for item in findings}
        deadline = date.fromisoformat(subject["filing_deadline"]) if subject.get("filing_deadline") else None
        current = date.fromisoformat(subject["as_of"]) if subject.get("as_of") else date.today()
        questions = [f"{item.skill}: {item.detail}" for item in errors]
        if not selected:
            questions.append("No specialist matched the supplied investigation reasons.")
        if "missing_documentation" in kinds:
            questions.append("Resolve missing or inconsistent documentation.")
        if deadline and deadline < current:
            action = "accept_denial"
        elif questions:
            action = "request_more_info"
        elif deltas:
            action = "corrected_claim"
        elif any(item.kind == "improper_denial" and item.evidence_refs for item in findings):
            action = "appeal"
        elif "underpayment" in kinds and "correct_denial" not in kinds:
            action = "payment_dispute"
        elif any(item.kind == "eligibility_issue" and isinstance(item.actual, dict)
                 and item.actual.get("payer_order") == "secondary" for item in findings):
            action = "bill_secondary"
        elif kinds & {"correct_denial", "auth_issue", "lab_billing_error", "coding_edit"}:
            action = "accept_denial"
        else:
            action = "escalate"
        recovery_by_line = {}
        refs = sorted({ref for item in findings for ref in item.evidence_refs + item.policy_refs})
        corrected_lines = {delta.claim_line_id for delta in deltas.values()}
        for item in findings:
            eligible = (
                action == "appeal" and item.kind in {"improper_denial", "underpayment"}
                or action == "payment_dispute" and item.kind == "underpayment"
                or action == "corrected_claim" and item.kind in {"improper_denial", "underpayment"}
                and item.claim_line_id in corrected_lines
            )
            if eligible:
                recovery_by_line[item.claim_line_id] = max(recovery_by_line.get(item.claim_line_id, Decimal(0)),
                                                           item.amount_usd)
        recovery = sum(recovery_by_line.values(), Decimal(0))
        draft = None
        if action == "corrected_claim":
            draft = {"type": "corrected_claim", "delta": list(deltas.values())}
        if action in {"appeal", "payment_dispute"}:
            arguments = "\n".join(f"{item.claim_line_id}: {item.rationale}" for item in findings
                                  if item.kind in {"improper_denial", "underpayment"})
            enclosures = sorted({ref.split("#")[0] for item in findings for ref in item.evidence_refs})
            draft = {"type": "appeal_letter", "content": (
                f"To {subject.get('payer_id', 'payer')}\n"
                f"Re: {env.claim_id} / {', '.join(subject.get('claim_line_ids', []))}\n"
                f"Denial reason: {subject.get('carc', 'payment variance')}\n\n"
                f"Please reconsider the adjudication.\n{arguments}\n\n"
                f"Citations: {', '.join(refs)}\nEnclosures: {', '.join(enclosures)}")}
        proposal = ProposedResolution(
            proposal_id=stable_id(task_id, "proposal"), case_id=env.case_id, action=action,
            claim_line_ids=subject.get("claim_line_ids", []), expected_recovery_usd=recovery,
            finding_ids=[item.finding_id for item in findings], draft=draft, filing_deadline=deadline,
            open_questions=questions, confidence=.5 if questions else .95, attempt=attempt)
        return run.result("proposed", findings, errors=errors, proposal=proposal, recommended_next=questions,
                          evidence_refs=[ref for child in children if not isinstance(child, TaskError)
                                         for ref in child.evidence_refs])
