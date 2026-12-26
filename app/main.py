import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routers.documents import router as documents_router
from app.api.routers.health import router as health_router
from app.api.routers.query import router as query_router
from app.config.settings import Settings
from app.container import AppContainer, build_container
from app.db.migrate import upgrade_database


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings: Settings = application.state.settings
    if application.state.migrate:
        await asyncio.to_thread(upgrade_database, settings.database_url)

    owns_container = application.state.container is None
    if owns_container:
        application.state.container = await asyncio.to_thread(build_container, settings)

    try:
        yield
    finally:
        container: AppContainer | None = application.state.container
        if owns_container and container is not None:
            await asyncio.to_thread(container.close)
            application.state.container = None


def create_app(
    settings: Settings | None = None,
    *,
    migrate: bool = True,
    container: AppContainer | None = None,
) -> FastAPI:
    config = settings if settings is not None else Settings()
    application = FastAPI(title=config.app_name, lifespan=_lifespan)
    application.state.settings = config
    application.state.migrate = migrate
    application.state.container = container
    application.include_router(health_router)
    application.include_router(documents_router)
    application.include_router(query_router)
    return application


app = create_app()
