from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import Session

CATEGORIES = {
    "shirt": "Shirts", "pants": "Pants", "shoes": "Shoes", "watch": "Watches"
}
SLOTS = {
    "shirt": ("Shirt", "shirt", True),
    "pants": ("Pants", "pants", True),
    "shoes": ("Shoes", "shoes", True),
    "watch": ("Watch", "watch", False),
    "layer": ("Layer", "shirt", False),
}


def new_id():
    return uuid4().hex


def make_engine(root: Path):
    engine = create_engine(URL.create("sqlite", database=str(root / "closet.sqlite3")))

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _record):
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")

    return engine


@contextmanager
def write_transaction(engine):
    with engine.connect() as connection:
        # Serialize writes before reading the current laundry and revision state.
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            with Session(bind=connection) as db:
                yield db
                db.flush()
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
