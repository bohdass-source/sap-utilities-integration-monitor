"""observation limits, unknown partner roles, follow-up times

Interfaces and partners of push and file sources are created from their events from now on. Events that were
processed before keep their empty interface.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TRUNCATE_TRIGGER = """
CREATE TRIGGER trg_audit_no_truncate BEFORE TRUNCATE ON audit_events
FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only();
"""
ROLES = (("interfaces", "sender_role"), ("interfaces", "receiver_role"), ("partners", "role"))


def upgrade() -> None:
    op.create_table(
        "rejected_entries",
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by", sa.UUID(), nullable=True),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"]),
        sa.ForeignKeyConstraint(["acknowledged_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_id", "reference"),
    )
    op.create_index(
        "ix_rejected_open",
        "rejected_entries",
        ["workspace_id"],
        postgresql_where=sa.text("acknowledged_at IS NULL"),
    )
    for table, column in ROLES:
        op.alter_column(table, column, existing_type=sa.Text(), nullable=True)
    op.add_column(
        "process_instances",
        sa.Column("observed_by", postgresql.ARRAY(sa.UUID()), server_default=sa.text("'{}'"), nullable=False),
    )
    op.execute("UPDATE process_instances SET observed_by = ARRAY[source_id]")
    op.add_column("messages", sa.Column("last_follow_up_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "reports",
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute("UPDATE reports SET recorded_at = created_at")
    op.execute(TRUNCATE_TRIGGER)


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_audit_no_truncate ON audit_events")
    op.drop_column("reports", "recorded_at")
    op.drop_column("messages", "last_follow_up_at")
    op.drop_column("process_instances", "observed_by")
    for table, column in ROLES:
        op.execute(f"UPDATE {table} SET {column} = '-' WHERE {column} IS NULL")
        op.alter_column(table, column, existing_type=sa.Text(), nullable=False)
    op.drop_table("rejected_entries")
