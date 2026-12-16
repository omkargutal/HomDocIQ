"""archives.link: web page of the OneDrive folder holding the ZIP

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("archives", sa.Column("link", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("archives", "link")
