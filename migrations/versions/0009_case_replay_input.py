"""Reviewer-supplied replay input for metadata-only cases (ADR-013b, option B, accepted 2026-10-01).

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-01

SQL-first: raw SQL through op.execute only.
- cases.replay_input: the question to replay, typed by the reviewer at promotion. Allowed ONLY on a promoted
  case whose snapshot holds no content (a metadata-only project); never blank. Turns still store no content.
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE cases ADD COLUMN replay_input text;
    ALTER TABLE cases ADD CONSTRAINT replay_input_only_on_promoted_metadata_only_case CHECK (
        replay_input IS NULL
        OR (
            state = 'promoted'
            AND coalesce((snapshot->>'content_stored')::boolean, false) = false
            AND length(btrim(replay_input)) > 0
        )
    );
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE cases DROP CONSTRAINT replay_input_only_on_promoted_metadata_only_case;
    ALTER TABLE cases DROP COLUMN replay_input;
    """)
