"""Stored content can expire, and one trace can be erased on request (ADR-025).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-22

SQL-first.
- projects.content_ttl_s: how long stored content is kept after it arrives. NULL = until an operator
  erases it (what `store_content` meant before); 0 = only until it has been scored.
- turns.content_erased_at: set when content is erased. An erased turn is a metadata-only turn from then
  on, so metadata_only_has_no_content (0002) guarantees the content columns are really empty.
- Two indexes keep the expiry sweep off turns that hold no content and make the "is this turn part of a
  gate run" check cheap.
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE projects ADD COLUMN content_ttl_s bigint CHECK (content_ttl_s >= 0);
    ALTER TABLE turns ADD COLUMN content_erased_at timestamptz;
    ALTER TABLE turns ADD CONSTRAINT erased_turn_has_no_content
        CHECK (content_erased_at IS NULL OR NOT content_stored);
    CREATE INDEX turns_with_content ON turns (project_id, created_at) WHERE content_stored;
    CREATE INDEX eval_run_attempts_turn ON eval_run_attempts (turn_id);
    """)


def downgrade() -> None:
    op.execute("""
    DROP INDEX eval_run_attempts_turn;
    DROP INDEX turns_with_content;
    ALTER TABLE turns DROP CONSTRAINT erased_turn_has_no_content;
    ALTER TABLE turns DROP COLUMN content_erased_at;
    ALTER TABLE projects DROP COLUMN content_ttl_s;
    """)
