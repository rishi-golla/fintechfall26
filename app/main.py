from contextlib import asynccontextmanager
import asyncio

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.claims import router as claims_router
from app.api.health import router
from app.api.tools import router as tools_router
from app.api.verification import router as verification_router
from app.api.workspace import router as workspace_router
from app.core.config import Settings
from app.db.session import build_engine


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config = settings if settings is not None else Settings()
        engine = build_engine(config)
        app.title = config.app_name
        app.state.engine = engine
        app.state.session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
        from app.demo_worker import run_demo_worker
        stop = asyncio.Event()
        task = asyncio.create_task(run_demo_worker(engine, stop))
        app.state.background_stop = stop
        try:
            yield
        finally:
            stop.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await engine.dispose()

    application = FastAPI(title="ClaimForge", lifespan=lifespan)
    application.include_router(router)
    application.include_router(claims_router)
    application.include_router(tools_router)
    application.include_router(verification_router)
    application.include_router(workspace_router)
    return application


app = create_app()
