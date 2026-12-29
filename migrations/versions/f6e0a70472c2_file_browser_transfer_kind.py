"""file browser and directory transfer kind

Revision ID: f6e0a70472c2
Revises: aa769750884b
"""
from alembic import op
import sqlalchemy as sa

revision = "f6e0a70472c2"
down_revision = "aa769750884b"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("file_transfers", sa.Column("kind", sa.String(length=20), nullable=False,
                                                server_default="file"))


def downgrade():
    op.drop_column("file_transfers", "kind")
