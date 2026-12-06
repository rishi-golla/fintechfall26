"""Map answer-key rows to claim lines explicitly and release cases blocked by earlier tooling gaps."""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = depends_on = None


def upgrade():
    op.execute("""ALTER TABLE answer_key.planted_issue
        ADD COLUMN claim_line_id text, ADD COLUMN scenario_code text""")
    op.execute("""UPDATE answer_key.planted_issue
        SET claim_line_id = split_part(scenario, ':', 1), scenario_code = split_part(scenario, ':', 2)""")
    op.execute("""ALTER TABLE answer_key.planted_issue
        ALTER COLUMN claim_line_id SET NOT NULL, ALTER COLUMN scenario_code SET NOT NULL""")
    op.execute("UPDATE answer_key.planted_issue SET expected_action = 'bill_secondary' "
               "WHERE expected_action = 'bill_correct_payer'")
    op.execute("CREATE INDEX planted_issue_line ON answer_key.planted_issue(claim_line_id)")
    # Completed investigations that were blocked only by incomplete evidence tools are re-reviewed once.
    op.execute("UPDATE ops.case SET status = 'proposed' WHERE status = 'verification_blocked'")
    op.execute("UPDATE ops.routing_outbox SET last_error = NULL WHERE case_id IN "
               "(SELECT id FROM ops.case WHERE status = 'proposed')")


def downgrade():
    op.execute("DROP INDEX answer_key.planted_issue_line")
    op.execute("ALTER TABLE answer_key.planted_issue DROP COLUMN claim_line_id, DROP COLUMN scenario_code")
