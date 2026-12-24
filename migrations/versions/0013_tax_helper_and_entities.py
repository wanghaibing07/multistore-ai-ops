"""Add store/channel tax entity switches and quarterly tax entries."""
from alembic import op
import sqlalchemy as sa

revision = "0013_tax_helper_and_entities"
down_revision = "0012_multi_channel_upstreams"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "store_settings",
        sa.Column("default_tax_entity", sa.String(length=30), nullable=False, server_default="personal"),
    )
    op.add_column(
        "store_settings",
        sa.Column("channel_tax_entities", sa.Text(), nullable=False, server_default="{}"),
    )
    op.add_column(
        "store_settings",
        sa.Column("tax_entity_name", sa.String(length=200), nullable=False, server_default=""),
    )

    op.create_table(
        "tax_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("quarter", sa.String(length=10), nullable=False),
        sa.Column("tax_entity", sa.String(length=30), nullable=False, server_default="sole_proprietor"),
        sa.Column("channel", sa.String(length=20), nullable=False, server_default="all"),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("category", sa.String(length=60), nullable=False, server_default=""),
        sa.Column("amount_fen", sa.Integer(), nullable=False),
        sa.Column("occurred_on", sa.String(length=10), nullable=False, server_default=""),
        sa.Column("invoice_no", sa.String(length=100), nullable=False, server_default=""),
        sa.Column("note", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("created_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_tax_entries_store_id", "tax_entries", ["store_id"], unique=False)
    op.create_index("ix_tax_entries_quarter", "tax_entries", ["quarter"], unique=False)
    op.create_index("ix_tax_entries_tax_entity", "tax_entries", ["tax_entity"], unique=False)
    op.create_index("ix_tax_entries_kind", "tax_entries", ["kind"], unique=False)


def downgrade():
    op.drop_index("ix_tax_entries_kind", table_name="tax_entries")
    op.drop_index("ix_tax_entries_tax_entity", table_name="tax_entries")
    op.drop_index("ix_tax_entries_quarter", table_name="tax_entries")
    op.drop_index("ix_tax_entries_store_id", table_name="tax_entries")
    op.drop_table("tax_entries")

    with op.batch_alter_table("store_settings") as batch_op:
        batch_op.drop_column("tax_entity_name")
        batch_op.drop_column("channel_tax_entities")
        batch_op.drop_column("default_tax_entity")
