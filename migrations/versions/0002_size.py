from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("item", sa.Column("size", sa.String(80), nullable=False, server_default=""))


def downgrade():
    op.drop_column("item", "size")
