import json
from datetime import date
from decimal import Decimal

import httpx
import pytest

from common.model_review import review_reasoning
from verification_learning.integrity_platform import Finding, Proposal, Validator

REF = "DOC-T#p1:6-27"
FINDING = Finding("F-T", "LINE-T", "improper_denial", Decimal("100"), (REF,))
PROPOSAL = Proposal("P-T", "CASE-T", "appeal", ("LINE-T",), Decimal("100"), ("F-T",), {"content": REF})
SOURCES = {"documents": {"DOC-T": {"kind": "authorization", "text": "Name: Authorization on file. Valid on service date."},
                         "DOC-OTHER": {"kind": "clinical_record", "text": "Uncited clinical history"}},
           "claim_lines": [{"claim_line_id": "LINE-T", "cpt": "81479", "carc": "197"}]}


def reviewer(answer, status=200, seen=None):
    async def respond(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        content = [{"type": "tool_use", "name": "record_review", "input": answer}] if answer else []
        return httpx.Response(status, json={"content": content})
    return httpx.AsyncClient(transport=httpx.MockTransport(respond))


@pytest.mark.asyncio
async def test_reviewer_is_skipped_without_a_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    async with reviewer({"supported": True, "reason": "ok"}) as http:
        assert await review_reasoning(http, PROPOSAL, [FINDING], SOURCES) is None


@pytest.mark.asyncio
async def test_reviewer_sends_only_cited_documents_and_returns_its_answer(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    seen = []
    async with reviewer({"supported": False, "reason": "The excerpt does not show approval."}, seen=seen) as http:
        review = await review_reasoning(http, PROPOSAL, [FINDING], SOURCES)
    assert review["supported"] is False and "approval" in review["reason"]
    sent = seen[0]["messages"][0]["content"]
    assert "Valid on service date" in sent and "Uncited clinical history" not in sent


@pytest.mark.asyncio
async def test_reviewer_failure_leaves_the_case_for_a_person(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    async with reviewer(None, status=401) as http:
        assert await review_reasoning(http, PROPOSAL, [FINDING], SOURCES) is None
    async with reviewer(None) as http:
        assert await review_reasoning(http, PROPOSAL, [FINDING], SOURCES) is None


def test_model_answer_decides_the_soft_check():
    def verdict(answer):
        result = Validator().verify(PROPOSAL, [FINDING], {}, as_of=date(2026, 1, 1),
                                    model_review=(lambda *_: answer) if answer is not None else None)
        return next(check.ok for check in result.checks if check.check_id == "V-02-MODEL")
    assert verdict(True) is True
    assert verdict(False) is False
    assert verdict(None) is False
