"""Initial claim intake and screening tables."""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = depends_on = None


def upgrade():
    for schema in ["core", "ops", "audit", "learning", "a2a", "answer_key"]:
        op.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("REVOKE ALL ON SCHEMA answer_key FROM PUBLIC")
    op.execute("""
CREATE TABLE core.claim (id text PRIMARY KEY, payer_id text NOT NULL, patient_id text NOT NULL,
 submitted_at timestamptz NOT NULL, status text NOT NULL, payload jsonb NOT NULL);
CREATE INDEX ON core.claim(payer_id, id);
CREATE INDEX ON core.claim(status, id);
CREATE TABLE core.claim_line (id text PRIMARY KEY, claim_id text NOT NULL REFERENCES core.claim(id),
 cpt text NOT NULL, charge numeric(14,2) NOT NULL, paid numeric(14,2) NOT NULL, carc text);
CREATE INDEX ON core.claim_line(claim_id);
CREATE INDEX ON core.claim_line(cpt);
CREATE INDEX ON core.claim_line(carc);
CREATE TABLE ops.intake_event (id text PRIMARY KEY, content_hash text UNIQUE NOT NULL,
 payload jsonb NOT NULL, published boolean NOT NULL DEFAULT false);
CREATE TABLE ops.case (id text PRIMARY KEY, claim_id text UNIQUE NOT NULL REFERENCES core.claim(id),
 status text NOT NULL DEFAULT 'queued', priority integer NOT NULL DEFAULT 1,
 dollars_at_risk numeric(14,2) NOT NULL);
CREATE INDEX ON ops.case(status);
CREATE TABLE ops.screen_result (claim_id text PRIMARY KEY REFERENCES core.claim(id),
 version text NOT NULL, findings jsonb NOT NULL);
CREATE TABLE ops.routing_outbox (id text PRIMARY KEY, case_id text UNIQUE NOT NULL REFERENCES ops.case(id),
 delivered boolean NOT NULL DEFAULT false, task_id text, transport text);
""")


def downgrade():
    for table in [
        "ops.routing_outbox",
        "ops.screen_result",
        "ops.case",
        "ops.intake_event",
        "core.claim_line",
        "core.claim",
    ]:
        op.execute(f"DROP TABLE {table}")
