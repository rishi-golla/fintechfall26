from app.auto_approval import route, sampled

CLAIM = {'filing_deadline': '2027-01-01', 'as_of': '2026-06-01'}


def review(verdict='verified', usd='200', action='appeal'):
    return {'proposal': {'action': action, 'expected_recovery_usd': usd}, 'verification': {'verdict': verdict}}


def unsampled_case():
    return next(f'CASE-{n}' for n in range(100) if not sampled(f'CASE-{n}'))


def test_clean_low_value_case_is_submitted_automatically():
    automatic, reason = route(unsampled_case(), '200', [review()], CLAIM)
    assert automatic and 'within' in reason


def test_exceptions_go_to_a_person_with_the_reason(monkeypatch):
    case = unsampled_case()
    assert route(case, '200', [review('needs_review')], CLAIM) == (False, 'Independent verification raised something for a person to check.')
    assert route(case, '200', [], CLAIM)[0] is False
    assert 'above' in route(case, '200', [review(usd='5420')], CLAIM)[1]
    # A write-off counts by the money given up, not by the zero expected recovery.
    assert 'above' in route(case, '5420', [review(usd='0', action='accept_denial')], CLAIM)[1]
    assert 'closed' in route(case, '200', [review()], {**CLAIM, 'as_of': '2027-02-01'})[1]
    monkeypatch.setenv('CLAIMFORGE_AUTO_SUBMIT_SAMPLE', '1')
    assert 'sample' in route(case, '200', [review()], CLAIM)[1]
    monkeypatch.setenv('CLAIMFORGE_AUTO_SUBMIT', '0')
    assert route(case, '200', [review()], CLAIM)[0] is False


def test_sample_is_stable_and_close_to_its_rate():
    picked = sum(sampled(f'CASE-{n}') for n in range(4000))
    assert sampled('CASE-7') == sampled('CASE-7') and 120 < picked < 280
