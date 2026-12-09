from app.api.verification import only_unanswered
from app.auto_approval import route

CLAIM = {'filing_deadline': '2027-01-01', 'as_of': '2026-06-01'}


def review(verdict='verified', usd='200'):
    return {'proposal': {'expected_recovery_usd': usd}, 'verification': {'verdict': verdict}}


def test_verified_cases_are_submitted_at_any_amount():
    assert route([review()], CLAIM)[0]
    assert route([review(usd='54200')], CLAIM)[0]


def test_unverified_or_late_cases_are_never_sent():
    assert route([review('needs_review')], CLAIM)[0] is False
    assert route([review(), review('rejected')], CLAIM)[0] is False
    assert route([], CLAIM)[0] is False
    assert 'closed' in route([review()], {**CLAIM, 'as_of': '2027-02-01'})[1]


def test_only_a_silent_reviewer_triggers_a_retry():
    def held(verdict='needs_review', unanswered=True):
        return {'verification': {'verdict': verdict, 'model_review_unanswered': unanswered}}
    ok = {'verification': {'verdict': 'verified'}}
    assert only_unanswered([ok, held()])
    assert not only_unanswered([ok])
    assert not only_unanswered([held(), held(unanswered=False)])
    assert not only_unanswered([held('rejected')])
