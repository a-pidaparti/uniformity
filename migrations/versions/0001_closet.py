from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "item",
        sa.Column("id", sa.String(32), primary_key=True),
        *(sa.Column(field, sa.String(), nullable=False) for field in (
            "name", "category", "subtype", "brand", "color", "tags", "notes", "created_at"
        )),
        sa.Column("dirty", sa.Boolean(), nullable=False),
        sa.Column("archived_at", sa.String()),
        sa.Column("photo_id", sa.String(32)),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.CheckConstraint("category IN ('shirt', 'pants', 'shoes', 'watch')"),
    )
    op.create_table(
        "photo",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("item_id", sa.String(32), sa.ForeignKey("item.id"), nullable=False),
        sa.Column("source_id", sa.String(32), sa.ForeignKey("photo.id")),
        sa.Column("original_type", sa.String()),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_index("ix_photo_item_id", "photo", ["item_id"])
    op.create_table(
        "outfit",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("notes", sa.String(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_table(
        "outfit_item",
        sa.Column("outfit_id", sa.String(32), sa.ForeignKey("outfit.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("slot", sa.String(), primary_key=True),
        sa.Column("item_id", sa.String(32), sa.ForeignKey("item.id"), nullable=False),
        sa.UniqueConstraint("outfit_id", "item_id"),
        sa.CheckConstraint("slot IN ('shirt', 'pants', 'shoes', 'watch', 'layer')"),
    )
    op.create_index("ix_outfit_item_item_id", "outfit_item", ["item_id"])
