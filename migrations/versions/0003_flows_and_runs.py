"""flows and runs: flows built in the dashboard's flow editor, and their runs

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
    existing = set(sa.inspect(op.get_bind()).get_table_names())   # the API may have made them already
    if "flows" not in existing:
        op.create_table(
            "flows",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("definition", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
    if "runs" not in existing:
        op.create_table(
            "runs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("flow_id", sa.Integer(), sa.ForeignKey("flows.id"), nullable=False, index=True),
            sa.Column("definition", sa.Text(), nullable=False),
            sa.Column("fresh", sa.Boolean(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, index=True),
            sa.Column("stage", sa.String(20)),
            sa.Column("read_done", sa.Integer(), nullable=False),
            sa.Column("ai_done", sa.Integer(), nullable=False),
            sa.Column("ai_total", sa.Integer(), nullable=False),
            sa.Column("archive_id", sa.Integer(), sa.ForeignKey("archives.id")),
            sa.Column("report_path", sa.Text()),
            sa.Column("counts", sa.Text()),
            sa.Column("error", sa.Text()),
            sa.Column("log", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("finished_at", sa.DateTime()),
        )


def downgrade():
    op.drop_table("runs")
    op.drop_table("flows")
