"""Persist Dashboard access policy.

Revision ID: 8a1b2c3d4e5f
Revises: f6e0a70472c2
"""
from alembic import op
import sqlalchemy as sa

revision = "8a1b2c3d4e5f"
down_revision = "f6e0a70472c2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("dashboard_policy", sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("allow_workstations", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    op.drop_table("dashboard_policy")
