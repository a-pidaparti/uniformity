"""Replace the all-or-nothing laundry flag with a count of dirty copies."""
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    # SQLite supports inline column checks without rebuilding the referenced item table.
    op.execute("ALTER TABLE item ADD COLUMN dirty_count INTEGER NOT NULL DEFAULT 0 "
               "CHECK (dirty_count BETWEEN 0 AND quantity)")
    op.execute("UPDATE item SET dirty_count = quantity WHERE dirty")
    op.drop_column("item", "dirty")


def downgrade():
    op.execute("ALTER TABLE item ADD COLUMN dirty BOOLEAN NOT NULL DEFAULT 0")
    # Older versions can only represent whether the garment is unavailable.
    op.execute("UPDATE item SET dirty = (dirty_count = quantity)")
    op.drop_column("item", "dirty_count")
