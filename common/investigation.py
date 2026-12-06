"""Investigation workflows over trusted tool outputs."""
from datetime import date
from decimal import Decimal

from common.config import SERVICES
from common.controls import (
    citation_query,
    resolve_span,
    supports_delta,
    verified_variance,
    verify_financial_result,
)
from common.envelope import (
    ClaimDelta,
    CorrectedClaimDraft,
    ResultArtifact,
    TaskError,
)
from common.resolution_plan import ResolutionPlan, build_proposal, choose_action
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
        findings, errors, approved = [], [], []
        outcome = "covered"
        payer = {"payer": subject["payer_id"]}
        member = {"member": subject["member_id"], "dos": subject["dos"]}
        needs_auth = any(str(line.get("carc", subject.get("carc"))) in {"15", "197"} for line in lines(env))
        evidence_env = env.model_copy(update={"subject": {
            **subject, "required_kinds": sorted(set(subject.get("required_kinds", [])) |
                                                 ({"authorization"} if needs_auth else set()))
        }})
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
            line_carc = str(line.get("carc", subject.get("carc", "")))
            required = {"get_payer_policy"}
            if env.task_type == "check_eligibility" or line_carc in {"22", "27", "31"}:
                required.update(("get_eligibility", "get_coverage_order"))
            if env.task_type == "check_medical_necessity" or line_carc == "50":
                required.add("check_dx_coverage")
            if env.task_type == "check_authorization" or line_carc in {"15", "197"}:
                required.add("get_authorizations")
            selected = await run.choose_tools(offered, stage=line["id"], required=sorted(required))
            results = {name: rows[0] for name, rows in selected.items() if rows}
            policy = results["get_payer_policy"]
            auth = results.get("get_authorizations", {})
            dx = results.get("check_dx_coverage", {})
            policy_refs = policy.get("policy_refs") or results.get("search_policy_text", {}).get("policy_refs", [])
            if not policy_refs:
                errors.append(TaskError(code="missing_policy", detail=f"No policy section for {line['id']}"))
                continue
            if (results.get("get_eligibility", {}).get("active") is False
                    or results.get("get_coverage_order", {}).get("payer_order", "primary") != "primary"):
                order = results.get("get_coverage_order", {})
                recovery = order.get("secondary_recovery", {}).get(line["id"])
                evidence_refs = order.get("evidence_refs", [])
                amount = max(Decimal(0), verified_variance(recovery)[3]) if recovery and evidence_refs else Decimal(0)
                findings.append(run.finding(
                    line["id"], "eligibility_issue", "Coverage or payer order differs on the date of service.",
                    actual={"payer_order": order.get("payer_order"), "payer_id": order.get("payer_id")},
                    policy_refs=order.get("policy_refs") or policy_refs, evidence_refs=evidence_refs, amount_usd=amount,
                    workings={**({"recovery": recovery} if amount else {}),
                              "content_hashes": order.get("content_hashes", {})}))
                outcome = "not_covered"
            if dx.get("covered") is False and line_carc == "50":
                child = await run.delegate("gather_evidence", evidence_env)
                if isinstance(child, TaskError):
                    errors.append(child)
                else:
                    for delta in child.supported_deltas:
                        if delta.field == "icd10" and delta.claim_line_id == line["id"]:
                            checked = await run.tool("check_dx_coverage", **payer, **code,
                                                     icd_list=[str(delta.value)])
                            if checked["covered"]:
                                approved.append(delta)
                findings.append(run.finding(
                    line["id"], "correct_denial", "The submitted diagnoses do not satisfy the coverage rule.",
                    policy_refs=dx.get("policy_refs") or policy_refs, evidence_refs=dx.get("evidence_refs", []),
                    workings={"content_hashes": dx.get("content_hashes", {})}))
                outcome = "not_covered"
            if auth and policy["authorization_required"] and line_carc in {"15", "197"} and line["cpt"] == subject["cpt"]:
                if auth["on_file"] and auth["valid_on_dos"]:
                    child = await run.delegate("gather_evidence", evidence_env)
                    if isinstance(child, TaskError):
                        errors.append(child)
                    evidence = [] if isinstance(child, TaskError) else child.evidence_by_kind.get("authorization", [])
                    findings.append(run.finding(
                        line["id"], "improper_denial", "Policy requires authorization and valid authorization is on file.",
                        policy_refs=auth.get("policy_refs") or policy_refs, evidence_refs=evidence,
                        workings={"content_hashes": {} if isinstance(child, TaskError) else child.evidence_hashes,
                                  "source": "get_authorizations", "payer": subject["payer_id"],
                                  "dos": subject["dos"], "cpt": line["cpt"],
                                  "denied_amount_usd": auth["denied_amount_usd"]},
                        amount_usd="0",
                        expected={"authorization_required": True}, actual={"authorization_on_file": True}))
                    outcome = "auth_on_file"
                else:
                    findings.append(run.finding(
                        line["id"], "auth_issue", "Policy requires authorization and valid authorization is missing.",
                        policy_refs=policy_refs, expected={"authorization_required": True},
                        actual={"authorization_on_file": auth["on_file"]}))
                    outcome = "auth_required"
        return run.result(outcome, findings, errors=errors, supported_deltas=approved)


class Audit(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        run = updater
        findings, workings = [], {}
        subject = env.subject
        remittance = {"claim_id": env.claim_id}
        for index, line in enumerate(lines(env)):
            line_id = line["id"]
            selected = {"claim_line_id": line_id}
            rate_args = {"payer": subject["payer_id"], "cpt": line["cpt"], "dos": subject["dos"]}
            count = line["units"]
            # A2A DataPart numbers round-trip through protobuf Struct as floats.
            if isinstance(count, float) and count.is_integer():
                count = int(count)
            units = {"cpt": line["cpt"], "units": count}
            edits = [{"code_a": line["cpt"], "code_b": other["cpt"]}
                     for other in lines(env)[index + 1:]]
            offered = {"get_contract_rate": [rate_args], "recompute_line": [selected],
                       "find_duplicates": [selected], "check_ncci_ptp": edits,
                       "check_mue": [units], "reconcile_remit": [remittance]}
            carc = str(line.get("carc", subject.get("carc", "")))
            targeted = subject.get("requested_checks", {}) if subject.get("corrective_scope") else {}
            audit_tools = {
                "recalculate_reimbursement": {"recompute_line"},
                "check_duplicates": {"find_duplicates"},
                "check_coding_edits": {"check_mue", "check_ncci_ptp"},
                "reconcile_remittance": {"reconcile_remit"},
            }
            required = {"recompute_line"}
            if env.task_type == "check_duplicates" or carc == "18":
                required.add("find_duplicates")
            if env.task_type == "check_coding_edits" or carc == "97" or line["units"] > 1:
                required.update(("check_mue", "check_ncci_ptp"))
            if env.task_type == "reconcile_remittance" or "reconcile_remittance" in subject.get("requested_checks", {}):
                required.add("reconcile_remit")
            audit_tool_names = tuple(offered)
            if targeted:
                required = set().union(*(audit_tools[skill] for skill, ids in targeted.items() if line_id in ids))
                offered = {name: rows for name, rows in offered.items() if name in required}
            selected_tools = await run.choose_tools(offered, stage=line_id, required=sorted(required))
            results = {name: selected_tools.get(name, []) for name in audit_tool_names}
            variance = next(iter(results["recompute_line"]), {})
            if variance.get("workings"):
                values = variance["workings"]
                verified_variance(values)
                if values.get("dos") and values["dos"] != subject["dos"]:
                    raise ValueError("Reimbursement workings use a different date of service")
                workings[line_id] = values
            duplicate = next(iter(results["find_duplicates"]), {})
            mue = next(iter(results["check_mue"]), {})
            pairs = results["check_ncci_ptp"]
            if variance.get("kind") in {"underpayment", "overpayment"}:
                expected, actual = verify_financial_result(variance)
                findings.append(run.finding(
                    line_id, variance["kind"], "The remittance exceeds the contract variance tolerance.",
                    amount_usd=variance["amount_usd"], workings=variance["workings"], expected=expected, actual=actual,
                    evidence_refs=variance.get("evidence_refs", []), policy_refs=variance.get("policy_refs", [])))
            if duplicate.get("duplicate"):
                findings.append(run.finding(line_id, "lab_billing_error", "Duplicate billing found.",
                                            evidence_refs=duplicate.get("evidence_refs", []),
                                            workings={"content_hashes": duplicate.get("content_hashes", {})}))
            if mue.get("exceeded") or any(pair["incorrect_bundling"] for pair in pairs):
                findings.append(run.finding(line_id, "coding_edit", "PTP or MUE check flagged a coding discrepancy.",
                                            policy_refs=mue.get("policy_refs", []),
                                            evidence_refs=mue.get("evidence_refs", []) +
                                            [ref for pair in pairs for ref in pair.get("evidence_refs", [])],
                                            workings={"content_hashes": {
                                                **mue.get("content_hashes", {}),
                                                **{k: v for pair in pairs
                                                   for k, v in pair.get("content_hashes", {}).items()}}}))
            for remit in results["reconcile_remit"]:
                discrepancies = [item for item in remit["discrepancies"]
                                 if item["claim_line_id"] == line_id and item.get("actual") != item.get("expected")]
                if discrepancies:
                    findings.append(run.finding(
                        line_id, "coding_edit", "Remittance fields disagree with source records.",
                        finding_key="remittance", workings={"discrepancies": discrepancies},
                        evidence_refs=sorted({ref for item in discrepancies for ref in item["evidence_refs"]}),
                        policy_refs=sorted({ref for item in discrepancies for ref in item["policy_refs"]}),
                    ))
        kinds = {finding.kind for finding in findings}
        outcomes = {"underpayment": "underpaid", "overpayment": "overpaid", "lab_billing_error": "duplicate",
                    "coding_edit": "coding_edit"}
        return run.result(next((outcome for kind, outcome in outcomes.items() if kind in kinds), "paid_correctly"),
                          findings, reimbursement_workings=workings)


def span_label(kind, query):
    terms = {"authorization", "requisition", "diagnosis", "repeat", "specimen", "submission", "payment"}
    return {"kind": kind, "topics": sorted(term for term in terms if term in query.casefold())}


class Evidence(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        run = updater
        subject = env.subject
        base = {"claim_id": env.claim_id}
        required = subject.get("required_kinds", [])
        packet_args = {**base, "required_kinds": required}
        followup = run.followup.get("documentation_received", [])
        if followup:
            async def refresh():
                docs = await self.api.tool("list_documents", base, env, task_id + ":refresh")
                packet = await self.api.tool("check_packet", packet_args, env, task_id + ":refresh-packet")
                return {"docs": docs, "packet": packet}
            updated = await run.step("refresh:" + stable_id(*followup), refresh)
            documents, packet = updated["docs"], updated["packet"]
        else:
            results = await run.choose_tools({"list_documents": [base], "check_packet": [packet_args]},
                                             stage="packet", required=("list_documents", "check_packet"))
            documents, packet = results["list_documents"][0], results["check_packet"][0]
        missing = [kind for kind in packet["missing"] if not (kind in followup and self.api_fixture)]
        if missing and (subject.get("request_missing", True) or env.task_type == "request_documentation"):
            for kind in missing:
                await run.tool("request_documentation", **base, kind=kind, reason="Required evidence is missing")
            raise Park("awaiting_documentation", required_kinds=missing)
        refs, hashes, excerpts = [], {}, {}
        source_docs = list(documents["documents"])
        if followup and not missing and self.api_fixture and "authorization" in followup:
            from common.fixtures import DOC
            if not any(item["doc_id"] == DOC for item in source_docs):
                source_docs.append({"doc_id": DOC, "kind": "authorization"})
        packet_refs = {item["evidence_ref"] for item in packet.get("supported_deltas", [])}
        if receipt := packet.get("timely_submission"):
            packet_refs.add(receipt["evidence_ref"])
        if packet.get("abn_ref"):
            packet_refs.add(packet["abn_ref"])
        required_docs = {ref.split("#")[0] for ref in packet_refs}
        required_docs.update(item["doc_id"] for item in source_docs if item["kind"] in required)
        retrieval = {"get_document": [{"doc_id": item["doc_id"]} for item in source_docs]}
        labels = {item["doc_id"]: item["kind"] if item["kind"] in {
            "requisition", "result", "authorization", "abn", "submission_receipt", "remittance", "contract"
        } else "other" for item in source_docs}
        selected = await run.choose_tools(retrieval, stage="documents:" + stable_id(*followup),
                                          labels={"get_document": [labels[item["doc_id"]] for item in source_docs]})
        docs = {doc["doc_id"]: doc for doc in selected["get_document"]}
        for item in source_docs:
            doc_id = item["doc_id"]
            if doc_id in required_docs and doc_id not in docs:
                docs[doc_id] = await run.tool("get_document", doc_id=doc_id)
        options = []
        for doc in docs.values():
            queries = {doc.get("citation_query") or doc["text"][:120]}
            if self.provider:
                queries.update(line.strip()[:120] for line in doc["text"].splitlines()[:8] if line.strip())
            for ref in packet_refs:
                if ref.split("#")[0] == doc["doc_id"]:
                    queries.add(citation_query(doc, ref))
            options.extend({"doc_id": doc["doc_id"], "query": query}
                           for query in sorted(queries) if query)
        selected = await run.choose_tools({"find_span": options}, stage="spans:" + stable_id(*followup),
                                          labels={"find_span": [span_label(labels[item["doc_id"]], item["query"])
                                                                for item in options]})
        selected_spans = {span["ref"]: span for span in selected["find_span"] if span}
        for args in options:
            doc_id, query = args["doc_id"], args["query"]
            doc = docs[doc_id]
            if doc_id in required_docs:
                span = await run.tool("find_span", **args)
                if span:
                    selected_spans[span["ref"]] = span
            for ref, span in selected_spans.copy().items():
                if ref.split("#")[0] == doc_id and citation_query(doc, ref) == query:
                    excerpt = resolve_span(doc, span, doc_id, query)
                    excerpts[ref] = (doc["kind"], excerpt)
                    refs.append(ref)
                    hashes[ref] = span["content_hash"]
                    selected_spans.pop(ref)
        if selected_spans:
            raise ValueError("Span did not match an offered source passage")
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
        receipt = packet.get("timely_submission")
        if receipt and line_ids and str(subject.get("carc")) == "29":
            ref = receipt["evidence_ref"]
            if (ref in excerpts and excerpts[ref][0] == "submission_receipt"
                    and receipt["submitted"] in excerpts[ref][1]
                    and date.fromisoformat(receipt["submitted"]) <= date.fromisoformat(receipt["deadline"])):
                findings.append(run.finding(
                    line_ids[0], "improper_denial", "The submission receipt predates the filing deadline.",
                    evidence_refs=[ref], policy_refs=packet.get("policy_refs", []),
                    workings={"content_hashes": {ref: hashes[ref]}, "submission": receipt}))
        deltas = []
        for raw in packet.get("supported_deltas", []):
            delta = ClaimDelta.model_validate(raw)
            if delta.claim_line_id not in line_ids or delta.evidence_ref not in hashes:
                continue
            if supports_delta(delta, *excerpts[delta.evidence_ref]):
                deltas.append(delta)
        for line_id in sorted({delta.claim_line_id for delta in deltas}):
            citations = sorted({delta.evidence_ref for delta in deltas if delta.claim_line_id == line_id})
            findings.append(run.finding(
                line_id, "lab_billing_error", "Source documentation supports a replacement claim.",
                evidence_refs=citations, policy_refs=packet.get("policy_refs", []),
                workings={"content_hashes": {ref: hashes[ref] for ref in citations}},
            ))
        return run.result("missing_documentation" if missing or packet["inconsistent"] else "documented",
                          findings, evidence_refs=refs, evidence_hashes=hashes, supported_deltas=deltas,
                          evidence_by_kind={kind: sorted(ref for ref, record in excerpts.items() if record[0] == kind)
                                            for kind in {item[0] for item in excerpts.values()}},
                          abn_refs=[ref for ref, (kind, _) in excerpts.items()
                                    if kind == "abn" and ref == packet.get("abn_ref")
                                    and excerpts[ref][1].startswith(f"Signed ABN for {env.claim_id}:")])

    @property
    def api_fixture(self):
        import os

        from common.config import fixture_mode
        return fixture_mode() and os.getenv("CLAIMFORGE_TOOL_SOURCE", "fixture") == "fixture"


SPECIALISTS = {
    "coverage": "check_authorization", "audit": "recalculate_reimbursement", "evidence": "gather_evidence"
}
REASONS = {
    "coverage": {"15", "31", "coverage", "eligibility", "missing_auth", "authorization", "medical_necessity", "197", "27", "22", "50",
                 "r-05", "r-06", "r-09"},
    "audit": {"audit", "underpayment", "overpayment", "duplicates", "coding_edit", "mue", "bundling", "18", "97",
              "r-01", "r-10", "r-11", "r-02", "r-04", "r-05", "r-06", "r-07", "r-08", "15", "197", "29", "50",
              "missing_auth", "authorization", "timely_filing", "remittance"},
    "evidence": {"evidence", "documentation", "timely_filing", "29", "r-04", "r-05", "r-06", "r-07", "r-08", "abn", "50"},
}


VERIFICATION_SKILLS = {
    "v-01": "recalculate_reimbursement",
    "v-03": "gather_evidence",
    "v-04": "retrieve_policy",
    "v-07": "check_documentation",
    "v-08": "check_duplicates",
    "v-09": "gather_evidence",
}
LOCAL_CHECKS = {"v-02", "v-05", "v-06"}


FINDING_CHECKS = {
    "eligibility_issue": "check_eligibility",
    "auth_issue": "check_authorization",
    "correct_denial": "check_medical_necessity",
    "underpayment": "recalculate_reimbursement",
    "overpayment": "recalculate_reimbursement",
    "coding_edit": "check_coding_edits",
    "lab_billing_error": "check_duplicates",
}


def superseded(finding, targets):
    agent = finding.workings.get("source_agent", finding.agent)
    skills = targets.get(agent, {})
    check = FINDING_CHECKS.get(finding.kind)
    if finding.kind == "improper_denial" and agent == "coverage":
        check = "check_authorization"
    elif finding.kind == "coding_edit" and "discrepancies" in finding.workings:
        check = "reconcile_remittance"
    elif agent == "evidence":
        return any(finding.claim_line_id in lines for lines in skills.values())
    return finding.claim_line_id in skills.get(check, set())


class Resolution(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        run = updater
        subject = env.subject
        retry = env.task_type == "reinvestigate_case"
        raw_attempt = subject.get("attempt")
        if retry and raw_attempt not in (2, 3):
            return run.result("needs_review", recommended_next=["Human review: corrective attempt limit."])
        attempt = int(raw_attempt) if retry else 1
        requests = (subject.get("failed_checks", []) + subject.get("open_concerns", [])
                    if retry else subject.get("screen_reasons", []))
        targets = {}
        unmapped = 0
        known_lines = set(subject.get("claim_line_ids", []))
        for item in requests:
            if isinstance(item, dict):
                if item.get("ok") is True or item.get("resolved") is True:
                    continue
                terms = {str(item[key]).lower() for key in
                         ("agent", "skill", "kind", "name", "check_id", "requested_investigation") if key in item}
                requested_lines = {item["claim_line_id"]} if "claim_line_id" in item else known_lines
            else:
                terms, requested_lines = {str(item).lower()}, known_lines
            terms.update(VERIFICATION_SKILLS[check] for check in terms.copy() if check in VERIFICATION_SKILLS)
            matched = bool(terms & LOCAL_CHECKS)
            for agent, fallback in SPECIALISTS.items():
                if not terms & (REASONS[agent] | {agent, *SERVICES[agent].skills}):
                    continue
                scope = requested_lines & known_lines
                if scope:
                    entry = targets.setdefault(agent, {})
                    skill = next((skill for skill in SERVICES[agent].skills if skill in terms), fallback)
                    entry.setdefault(skill, set()).update(scope)
                    matched = True
            if not matched:
                unmapped += 1

        delegated = {}
        for agent, requested in targets.items():
            # A single specialist can handle multiple checks on its scoped lines.
            skill = next(iter(requested)) if len(requested) == 1 else SPECIALISTS[agent]
            scope = set().union(*requested.values())
            delegated[skill] = env.model_copy(update={"subject": {
                **subject, "claim_line_ids": sorted(scope), "lines": [line for line in lines(env) if line["id"] in scope],
                "requested_checks": {key: sorted(value) for key, value in requested.items()},
                "corrective_scope": retry,
            }})
        retained = []
        prior_deltas = []
        if retry and subject.get("previous_proposal_id"):
            stored = await self.store.call(
                self.store.previous_resolution, env.case_id, env.claim_id, subject["previous_proposal_id"]
            )
            if not stored:
                return run.result("needs_review", recommended_next=["Previous proposal is unavailable for this case."])
            previous = ResultArtifact.model_validate(stored)
            if previous.proposal.attempt != attempt - 1:
                return run.result("needs_review", recommended_next=["Previous proposal attempt does not match."])
            verified = set(subject.get("verified_finding_ids", []))
            retained = [finding for finding in previous.findings if finding.finding_id in verified
                        and finding.claim_line_id in known_lines and not superseded(finding, targets)]
            cited = {ref for finding in retained for ref in finding.evidence_refs}
            if isinstance(previous.proposal.draft, CorrectedClaimDraft):
                prior_deltas = [delta for delta in previous.proposal.draft.delta if delta.evidence_ref in cited]
        children = await run.delegate(delegated, env, "fanout")
        errors = [item for item in children if isinstance(item, TaskError)]
        errors.extend(error for child in children if not isinstance(child, TaskError) for error in child.errors)
        findings = retained + list({finding.finding_id: finding for child in children if not isinstance(child, TaskError)
                         for finding in child.findings}.values())
        approved_icd = {delta.model_dump_json() for skill, child in zip(delegated, children, strict=True)
                        if not isinstance(child, TaskError) and skill in SERVICES["coverage"].skills
                        for delta in child.supported_deltas if delta.field == "icd10"}
        deltas = {delta.model_dump_json(): delta for child in children if not isinstance(child, TaskError)
                  for delta in child.supported_deltas
                  if delta.field != "icd10" or delta.model_dump_json() in approved_icd}
        deltas.update({delta.model_dump_json(): delta for delta in prior_deltas})
        # A substantiated correction supersedes a denial based solely on the submitted codes.
        supported_refs = {delta.evidence_ref for delta in deltas.values()}
        findings = [item for item in findings if not (
            item.agent == "evidence" and item.kind == "lab_billing_error"
            and not supported_refs.intersection(item.evidence_refs))]
        corrected_diagnoses = {item.claim_line_id for item in deltas.values() if item.field == "icd10"}
        findings = [item for item in findings if not (item.agent == "coverage"
                    and item.kind == "correct_denial" and item.claim_line_id in corrected_diagnoses)]
        reimbursed = {line: value for child in children if not isinstance(child, TaskError)
                     for line, value in child.reimbursement_workings.items()}
        corrected_lines = {delta.claim_line_id for delta in deltas.values()}
        for idx, item in enumerate(findings):
            if item.kind != "improper_denial" and not (
                item.agent == "evidence" and item.kind == "lab_billing_error" and item.claim_line_id in corrected_lines
            ):
                continue
            workings = reimbursed.get(item.claim_line_id) or item.workings.get("recovery")
            if workings and item.evidence_refs:
                amount = max(Decimal(0), verified_variance(workings)[3])
                if item.amount_usd != amount or "recovery" not in item.workings:
                    findings[idx] = item.model_copy(update={
                        "finding_id": stable_id(task_id, item.finding_id, "valuation"),
                        "agent": "resolution", "instr_version": run.context["instr_version"],
                        "memory_ids": run.context["memory_ids"], "amount_usd": amount,
                        "workings": {**item.workings, "recovery": workings, "source_finding_id": item.finding_id,
                                     "source_agent": item.agent},
                    })
        kinds = {item.kind for item in findings}
        deadline = date.fromisoformat(subject["filing_deadline"]) if subject.get("filing_deadline") else None
        current = date.fromisoformat(subject["as_of"]) if subject.get("as_of") else date.today()
        questions = [f"{item.skill}: {item.detail}" for item in errors]
        if retry and unmapped:
            questions.append("One or more unresolved checks could not be mapped to a specialist.")
        elif not delegated and not retained:
            questions.append("No specialist matched the supplied investigation reasons.")
        if not deadline and kinds & {"underpayment", "improper_denial", "lab_billing_error"}:
            questions.append("Confirm the applicable filing deadline.")
        if retry and any(item.get("severity") == "high" and not item.get("resolved")
                         for item in subject.get("open_concerns", []) if isinstance(item, dict)):
            questions.append("Independent review must resolve the high-severity concern.")
        shared_questions = list(questions)
        if "missing_documentation" in kinds:
            questions.append("Resolve missing or inconsistent documentation.")
        expired = bool(deadline and deadline < current)
        abns = {ref for child in children if not isinstance(child, TaskError) for ref in child.abn_refs}
        action = choose_action(findings, deltas, expired=expired, questions=questions, abn_refs=abns)
        if action == "bill_patient":
            for idx, item in enumerate(findings):
                if item.kind == "correct_denial":
                    findings[idx] = item.model_copy(update={
                        "finding_id": stable_id(task_id, item.finding_id, "abn"),
                        "agent": "resolution", "instr_version": run.context["instr_version"],
                        "memory_ids": run.context["memory_ids"],
                        "evidence_refs": sorted(set(item.evidence_refs) | abns),
                        "workings": {**item.workings, "source_agent": item.agent, "source_finding_id": item.finding_id},
                    })
        proposal = build_proposal(
            env, proposal_id=stable_id(task_id, "proposal"), action=action,
            line_ids=subject.get("claim_line_ids", []), findings=findings, deltas=list(deltas.values()),
            deadline=deadline, questions=questions, attempt=attempt,
        )
        grouped = {}
        for line in proposal.claim_line_ids:
            line_findings = [item for item in findings if item.claim_line_id == line]
            line_deltas = [delta for delta in deltas.values() if delta.claim_line_id == line]
            if not line_findings and not line_deltas:
                continue
            line_action = choose_action(line_findings, line_deltas, expired=expired,
                                        questions=shared_questions,
                                        abn_refs=abns if any(abns.intersection(item.evidence_refs)
                                                            for item in line_findings) else ())
            scope = grouped.setdefault(line_action, ([], [], []))
            scope[0].append(line)
            scope[1].extend(line_findings)
            scope[2].extend(line_deltas)
        if len(grouped) > 1:
            proposals = [build_proposal(
                env, proposal_id=stable_id(task_id, "line-action", line_action), action=line_action,
                line_ids=scope[0], findings=scope[1], deltas=scope[2], deadline=deadline,
                questions=questions, attempt=attempt,
            ) for line_action, scope in sorted(grouped.items())]
            plan = ResolutionPlan(proposals=proposals, expected_recovery_usd=sum(
                (item.expected_recovery_usd for item in proposals), Decimal(0)))
            plan.validate_findings(env.case_id, findings, attempt=attempt)

            async def save_plan():
                return plan.model_dump(mode="json")

            await run.step("resolution_plan", save_plan)
        next_steps = list(questions)
        denied_by_line = {item.claim_line_id: item.amount_usd for item in findings if item.kind == "improper_denial"}
        if action == "accept_denial" and sum(denied_by_line.values()) > Decimal(1000):
            next_steps.append("Manager approval required for high-value denial acceptance (P-003).")
        if proposal.expected_recovery_usd > Decimal(5000) or (
            len(grouped) > 1 and plan.expected_recovery_usd > Decimal(5000)
        ):
            next_steps.append("Manager approval required after analyst approval (P-003).")
        if len(grouped) > 1:
            next_steps.append("Separate line actions require coordinated independent review.")
        hashes = {}
        observations = [child.evidence_hashes for child in children if not isinstance(child, TaskError)]
        observations.extend(item.workings.get("content_hashes", {}) for item in findings)
        for observed in observations:
            for ref, digest in observed.items():
                if ref in hashes and hashes[ref] != digest:
                    raise ValueError("Conflicting investigator evidence hashes")
                hashes[ref] = digest
        return run.result("proposed", findings, errors=errors, proposal=proposal, recommended_next=next_steps,
                          evidence_hashes=hashes,
                          evidence_refs=[ref for child in children if not isinstance(child, TaskError)
                                         for ref in child.evidence_refs])
