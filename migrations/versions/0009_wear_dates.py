"""Reconcile deployed layer databases with the wear date added on main."""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"


def upgrade():
    # Early installations ran 0007 before it included the audit column.
    columns = sa.inspect(op.get_bind()).get_columns("item")
    if not any(column["name"] == "last_dirty_at" for column in columns):
        op.add_column("item", sa.Column("last_dirty_at", sa.String()))


def downgrade():
    # The canonical 0007 schema already includes this column.
    pass
