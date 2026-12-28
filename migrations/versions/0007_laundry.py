"""Track per-copy laundry and the most recent recorded dirty action."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"


def upgrade():
    op.add_column("item", sa.Column(
        "dirty_count", sa.Integer(), sa.CheckConstraint("dirty_count BETWEEN 0 AND quantity"),
        nullable=False, server_default="0",
    ))
    op.add_column("item", sa.Column("last_dirty_at", sa.String()))
    # The old flag applied to the entire stack. Its change time is unknown.
    op.execute("UPDATE item SET dirty_count = quantity WHERE dirty")
    op.drop_column("item", "dirty")


def downgrade():
    op.add_column("item", sa.Column("dirty", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE item SET dirty = 1 WHERE dirty_count = quantity")
    op.drop_column("item", "last_dirty_at")
    op.drop_column("item", "dirty_count")
