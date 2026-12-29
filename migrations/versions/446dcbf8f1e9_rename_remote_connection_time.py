""" rename_remote_connection_time

Revision ID: 446dcbf8f1e9
Revises: 7870e5fdffe3
"""
from alembic import op
import sqlalchemy as sa


revision = '446dcbf8f1e9'
down_revision = '7870e5fdffe3'
branch_labels = None
depends_on = None

def upgrade():
    op.alter_column("remote_sessions", "consent_at", new_column_name="connected_at")

def downgrade():
    op.alter_column("remote_sessions", "connected_at", new_column_name="consent_at")
