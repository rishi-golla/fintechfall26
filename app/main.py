from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.claims import router as claims_router
from app.api.health import router
from app.api.tools import router as tools_router
from app.core.config import Settings
from app.db.session import build_engine


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config = settings if settings is not None else Settings()
        engine = build_engine(config)
        app.title = config.app_name
        app.state.session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
        try:
            yield
        finally:
            await engine.dispose()

    application = FastAPI(title="ClaimForge", lifespan=lifespan)
    application.include_router(router)
    application.include_router(claims_router)
    application.include_router(tools_router)
    return application


app = create_app()
