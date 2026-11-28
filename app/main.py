from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.expreso.client import ExpresoClient
from app.config.settings import Settings, get_settings
from app.controllers import batches_controller, events_controller, shipments_controller


def create_app(settings: Settings | None = None) -> FastAPI:
    """Builds the API. The one Expreso client lives as long as the app does."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.expreso_client = ExpresoClient(
            base_url=settings.expreso_base_url,
            api_key=settings.expreso_api_key,
            timeout=settings.expreso_timeout_seconds,
            max_attempts=settings.expreso_max_attempts,
            backoff_seconds=settings.expreso_backoff_seconds,
        )
        try:
            yield
        finally:
            app.state.expreso_client.close()

    app = FastAPI(title="LogiSur Bridge", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    app.include_router(shipments_controller.router)
    app.include_router(batches_controller.router)
    app.include_router(events_controller.router)
    return app


app = create_app()
