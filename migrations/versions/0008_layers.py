"""Allow two more garment categories without changing existing classifications."""
from alembic import op

revision = "0008"
down_revision = "0007"

ORIGINAL = "category IN ('shirt', 'pants', 'shoes', 'watch')"
EXPANDED = "category IN ('shirt', 'pants', 'shoes', 'watch', 'overlayer', 'underlayer')"


def replace_check(old, new):
    # SQLite requires a table swap. Preserve the inline quantity and laundry
    # checks, which Alembic reflection can omit for unnamed constraints.
    connection = op.get_bind()
    sql = connection.exec_driver_sql
    if not connection.connection.driver_connection.in_transaction:
        sql("BEGIN IMMEDIATE")
    ddl = sql("SELECT sql FROM sqlite_master WHERE type='table' AND name='item'").scalar_one()
    if ddl.count(old) != 1:
        raise RuntimeError("Unexpected item category constraint")
    extras = sql("SELECT sql FROM sqlite_master WHERE tbl_name='item' "
                 "AND type IN ('index','trigger') AND sql IS NOT NULL").scalars().all()
    sql("CREATE TABLE item_new " + ddl[ddl.index("("):].replace(old, new))
    sql("INSERT INTO item_new SELECT * FROM item")
    # Photo and saved outfit references must resolve again before commit.
    sql("PRAGMA defer_foreign_keys = ON")
    sql("DROP TABLE item")
    sql("ALTER TABLE item_new RENAME TO item")
    for statement in extras:
        sql(statement)
    if sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Broken wardrobe references after category migration")
    sql("PRAGMA defer_foreign_keys = OFF")


def upgrade():
    replace_check(ORIGINAL, EXPANDED)


def downgrade():
    if op.get_bind().exec_driver_sql("SELECT 1 FROM item WHERE category IN ('overlayer','underlayer') LIMIT 1").first():
        raise RuntimeError("Reclassify layers before downgrading.")
    replace_check(EXPANDED, ORIGINAL)
