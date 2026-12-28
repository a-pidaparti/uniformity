import os
from pathlib import Path

from alembic import context

from closet.models import Base
from closet.storage import make_engine


def migrate(connection):
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    migrate(connection)
else:
    root = Path(os.environ.get("CLOSET_DATA_DIR", "data")).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with make_engine(root).connect() as connection:
        migrate(connection)
