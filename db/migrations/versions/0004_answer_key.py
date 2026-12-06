"""Persist synthetic benchmark labels separately from agent-visible claims."""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE answer_key.planted_issue (
        claim_id text NOT NULL REFERENCES core.claim(id),
        scenario text NOT NULL,
        expected_kind text NOT NULL,
        expected_action text NOT NULL,
        expected_recovery numeric(14,2) NOT NULL DEFAULT 0,
        PRIMARY KEY (claim_id, scenario))""")
    op.execute("REVOKE ALL ON answer_key.planted_issue FROM PUBLIC")
    op.execute("""CREATE TABLE ops.proposal_review (
        id text PRIMARY KEY, case_id text NOT NULL REFERENCES ops.case(id),
        task_id text NOT NULL, payload jsonb NOT NULL, status text NOT NULL DEFAULT 'pending',
        edited_by text, analyst text, approved_by text, note text NOT NULL DEFAULT '', version integer NOT NULL DEFAULT 1,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE ops.payer_decision (
        proposal_id text PRIMARY KEY REFERENCES ops.proposal_review(id),
        case_id text NOT NULL REFERENCES ops.case(id), payload jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE ops.review_event (
        id bigserial PRIMARY KEY, proposal_id text NOT NULL REFERENCES ops.proposal_review(id),
        actor text NOT NULL, action text NOT NULL, note text NOT NULL DEFAULT '',
        created_at timestamptz NOT NULL DEFAULT now())""")


def downgrade():
    op.execute("DROP TABLE ops.review_event, ops.payer_decision, ops.proposal_review, answer_key.planted_issue")
