from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import Settings


def build_engine(settings: Settings):
    return create_async_engine(settings.database_url, pool_pre_ping=True, connect_args={"connect_timeout": 5})


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session