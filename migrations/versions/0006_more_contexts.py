from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"


def upgrade():
    for context in ("lounge", "gym", "other"):
        op.add_column("item", sa.Column(context, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    for context in ("lounge", "gym", "other"):
        op.drop_column("item", context)
