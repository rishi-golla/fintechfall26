"""Record when each case arrived, so the queue can list the latest first."""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = depends_on = None


def upgrade():
    op.execute('ALTER TABLE ops."case" ADD COLUMN created_at timestamptz NOT NULL DEFAULT clock_timestamp()')
    op.execute('CREATE INDEX case_created_at ON ops."case"(created_at DESC)')


def downgrade():
    op.execute('ALTER TABLE ops."case" DROP COLUMN created_at')
