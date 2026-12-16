from alembic import context
from sqlalchemy import create_engine

from backend import config
from backend.database.models import Base

with create_engine(config.DATABASE_URL).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
