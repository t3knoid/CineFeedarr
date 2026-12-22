"""Collection-scoped source membership.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "collection_memberships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("collection", sa.String(100), nullable=False),
        sa.Column("source", sa.String(80), nullable=False),
        sa.Column("external_id", sa.String(500), nullable=False),
        sa.Column("movie_id", sa.Integer(), sa.ForeignKey("movies.id"), nullable=False),
        sa.UniqueConstraint("collection", "source", "external_id", name="uq_collection_source_external"),
    )
    op.create_index("ix_collection_memberships_movie_id", "collection_memberships", ["movie_id"])


def downgrade():
    op.drop_index("ix_collection_memberships_movie_id", table_name="collection_memberships")
    op.drop_table("collection_memberships")
