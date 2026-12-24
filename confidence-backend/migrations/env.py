"""Alembic environment. Uses the app's own engine and models."""
from alembic import context

from db import Base, engine

target_metadata = Base.metadata


def _run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        # SQLite cannot ALTER most things; batch mode rebuilds the table.
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


# db.init_db passes the connection that holds its lock.
_connection = context.config.attributes.get("connection")
if _connection is not None:
    _run(_connection)
else:
    with engine.connect() as _own:
        _run(_own)
