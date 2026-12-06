"""Persist independent verification of A2A investigations."""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = depends_on = None


def upgrade():
    op.execute('''CREATE TABLE ops.verification (
        task_id text PRIMARY KEY, case_id text NOT NULL REFERENCES ops.case(id),
        payload jsonb NOT NULL, content_hash text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now())''')

    op.execute("""CREATE INDEX verification_case ON ops.verification(case_id,created_at);
        CREATE TABLE ops.audit_event (
            case_id text NOT NULL, sequence integer NOT NULL, event_id text NOT NULL UNIQUE,
            event jsonb NOT NULL, prev_hash text NOT NULL, hash text NOT NULL,
            PRIMARY KEY(case_id,sequence), UNIQUE(case_id,prev_hash));
        CREATE TABLE ops.instruction_version (
            agent text NOT NULL, version integer NOT NULL, instructions text NOT NULL,
            run_id text NOT NULL UNIQUE, PRIMARY KEY(agent,version));
        CREATE TABLE ops.learning_benchmark (run_id text PRIMARY KEY, payload jsonb NOT NULL);
    """)


def downgrade():
    op.execute('DROP TABLE ops.learning_benchmark, ops.instruction_version, ops.audit_event')
    op.execute('DROP TABLE ops.verification')
