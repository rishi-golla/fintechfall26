"""Lessons the Learning agent draws from held-back proposals."""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE ops.lesson (
        id text PRIMARY KEY, agent text NOT NULL, payer_id text NOT NULL, cpt text NOT NULL,
        check_name text NOT NULL, lesson text NOT NULL, instruction text NOT NULL, model text,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp());
    CREATE INDEX lesson_scope ON ops.lesson(agent,payer_id,cpt);
    CREATE TABLE ops.lesson_source (
        task_id text NOT NULL, proposal_id text NOT NULL,
        lesson_id text NOT NULL REFERENCES ops.lesson(id), case_id text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (task_id, proposal_id));
    CREATE INDEX lesson_source_lesson ON ops.lesson_source(lesson_id)""")


def downgrade():
    op.execute("DROP TABLE ops.lesson_source, ops.lesson")
