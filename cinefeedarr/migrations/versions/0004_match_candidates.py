"""Persist heuristic TMDB candidates for manual review.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "match_candidates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("tmdb_id", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("discovered_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "source",
            "external_id",
            "tmdb_id",
            name="uq_match_candidate_source_external_tmdb",
        ),
    )
    op.create_index("ix_match_candidates_source", "match_candidates", ["source"])
    op.create_index("ix_match_candidates_external_id", "match_candidates", ["external_id"])


def downgrade() -> None:
    op.drop_index("ix_match_candidates_external_id", table_name="match_candidates")
    op.drop_index("ix_match_candidates_source", table_name="match_candidates")
    op.drop_table("match_candidates")
