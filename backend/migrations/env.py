from alembic import context
from sqlalchemy import Connection

from app.config import Settings


def migrate(connection: Connection) -> None:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


supplied_connection = context.config.attributes.get("connection")
if supplied_connection is not None:
    migrate(supplied_connection)
else:
    engine = Settings.load().engine(admin=True)
    with engine.connect() as connection:
        migrate(connection)
    engine.dispose()
