from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from alembic import command
from alembic.config import Config
from sqlalchemy.exc import IntegrityError

from closet.storage import make_engine


class LaundryMigration(unittest.TestCase):
    def test_existing_laundry_and_photo_survive_upgrade(self):
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        with TemporaryDirectory() as directory:
            engine = make_engine(Path(directory))
            with engine.begin() as connection:
                config.attributes["connection"] = connection
                command.upgrade(config, "0006")
                sql = connection.exec_driver_sql
                sql("""INSERT INTO item
                       (id, name, category, subtype, brand, color, tags, notes, created_at, revision, quantity, dirty)
                       VALUES (?, 'Tee', 'shirt', '', '', '', '', '', '2025', 1, 3, ?)""",
                    [("a", 1), ("b", 0)])
                sql("""INSERT INTO photo (id, item_id, width, height, created_at)
                       VALUES ('photo', 'a', 100, 100, '2025')""")
                sql("INSERT INTO outfit VALUES ('o', 'Saved', '', 1, '2025')")
                sql("INSERT INTO outfit_item VALUES ('o', 'layer', 'a')")
                command.upgrade(config, "head")
                self.assertEqual(sql("SELECT item_id FROM outfit_item WHERE slot='layer'").scalar(), "a")
                self.assertEqual(sql("SELECT category FROM item WHERE id='a'").scalar(), "shirt")
                self.assertEqual(sql("PRAGMA foreign_key_check").all(), [])
                with self.assertRaises(IntegrityError):
                    sql("UPDATE item SET category='unknown'")
                with self.assertRaises(IntegrityError):
                    sql("UPDATE item SET quantity=0 WHERE id='b'")
                self.assertEqual(sql("SELECT quantity, dirty_count FROM item ORDER BY id").all(), [(3, 3), (3, 0)])
                self.assertEqual(sql("SELECT item_id FROM photo").scalar(), "a")
                for count in (-1, 4):
                    with self.assertRaises(IntegrityError):
                        sql("UPDATE item SET dirty_count = ?", (count,))
                command.downgrade(config, "0006")
                self.assertEqual(sql("SELECT dirty FROM item ORDER BY id").all(), [(1,), (0,)])
            engine.dispose()
