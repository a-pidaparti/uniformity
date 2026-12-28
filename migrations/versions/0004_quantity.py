from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("item", "draft"):
        op.add_column(table, sa.Column("quantity", sa.Integer(), sa.CheckConstraint("quantity > 0"),
                                      nullable=False, server_default="1"))


def downgrade():
    for table in ("draft", "item"):
        op.drop_column(table, "quantity")
