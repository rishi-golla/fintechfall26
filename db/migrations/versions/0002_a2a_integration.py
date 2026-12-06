"""Stored documents and retryable A2A delivery; preserves existing claim data."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
ALTER TABLE core.claim_line ALTER COLUMN paid DROP NOT NULL;
ALTER TABLE ops.case ADD COLUMN score integer NOT NULL DEFAULT 0;
ALTER TABLE ops.routing_outbox ADD COLUMN attempts integer NOT NULL DEFAULT 0;
ALTER TABLE ops.routing_outbox ADD COLUMN retry_at timestamptz;
ALTER TABLE ops.routing_outbox ADD COLUMN last_error text;
ALTER TABLE ops.routing_outbox ADD COLUMN polled_at timestamptz;
ALTER TABLE ops.routing_outbox ADD COLUMN task_state text;
ALTER TABLE ops.routing_outbox ADD COLUMN task_snapshot jsonb;
ALTER TABLE ops.routing_outbox ADD COLUMN completed boolean NOT NULL DEFAULT false;
CREATE INDEX routing_pending ON ops.routing_outbox(delivered, retry_at);
CREATE TABLE core.document (id text PRIMARY KEY, claim_id text NOT NULL REFERENCES core.claim(id),
 kind text NOT NULL, text text NOT NULL, content_hash text NOT NULL, page_map jsonb NOT NULL);
CREATE INDEX document_claim_id ON core.document(claim_id);
""")
    # Old simulated deliveries are not real A2A admissions. Make them eligible once.
    op.execute("""UPDATE ops.routing_outbox SET delivered=false, task_id=NULL, transport=NULL
                  WHERE transport='fixture'""")


def downgrade():
    op.execute("DROP TABLE core.document")
    op.execute("DROP INDEX ops.routing_pending")
    for column in [
        "attempts",
        "retry_at",
        "last_error",
        "polled_at",
        "task_state",
        "task_snapshot",
        "completed",
    ]:
        op.execute(f"ALTER TABLE ops.routing_outbox DROP COLUMN {column}")
    op.execute("ALTER TABLE ops.case DROP COLUMN score")
    # Refuse downgrade if unpaid/no-remit lines exist rather than inventing a payment.
    op.execute("ALTER TABLE core.claim_line ALTER COLUMN paid SET NOT NULL")
