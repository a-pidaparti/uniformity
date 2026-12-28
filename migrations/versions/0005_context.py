from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    for context in ("work", "bar"):
        op.add_column("item", sa.Column(context, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    for context in ("work", "bar"):
        op.drop_column("item", context)
