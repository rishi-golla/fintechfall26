from alembic import context
from sqlalchemy import create_engine

from app.core.config import Settings
from app.db.base import Base

engine = create_engine(Settings().database_url)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, include_schemas=True)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
