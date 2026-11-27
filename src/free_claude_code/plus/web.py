"""Serveur web de FCC+ : assistant d'installation et application (phase 3).

Il n'écoute que sur 127.0.0.1. Chaque requête doit venir de cette machine
(adresse et en-tête Host locaux), et chaque action doit porter l'en-tête
``X-FCCPlus`` : une page d'un autre site ne peut donc pas déclencher
d'action (protection contre les requêtes intersites).
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from importlib import resources
from typing import Annotated

from fastapi import Body, Depends, FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from loguru import logger

from free_claude_code.core.json_types import JsonObject

from .app.api import build_router
from .app.events import EventBus
from .app.plugins import PluginManager
from .app.sessions import SessionManager
from .assistant.catalog import fetch_catalog, weekly_check
from .assistant.service import AssistantError, AssistantService
from .config import load_plus_config
from .guards import require_action, require_local
from .installation import load_state, save_state
from .keychain import NVIDIA_KEY, SecretStore
from .supervisor import Supervisor

CATALOG_CHECK_INTERVAL = 6 * 3600


def page_html() -> str:
    return (
        resources.files("free_claude_code.plus.assistant")
        .joinpath("page.html")
        .read_text(encoding="utf-8")
    )


def create_app(
    service: AssistantService,
    supervisor: Supervisor,
    store: SecretStore,
    *,
    manager: SessionManager | None = None,
    bus: EventBus | None = None,
    plugins: PluginManager | None = None,
) -> FastAPI:
    async def catalog_loop() -> None:
        while True:
            state = load_state()
            if weekly_check(
                state, load_plus_config(), lambda: fetch_catalog(store.get(NVIDIA_KEY))
            ):
                save_state(state)
                if state.alertes_catalogue:
                    logger.warning(
                        "FCC+ : catalogue NVIDIA — {}",
                        " ".join(state.alertes_catalogue),
                    )
            await asyncio.sleep(CATALOG_CHECK_INTERVAL)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        task = asyncio.create_task(catalog_loop())
        try:
            yield
        finally:
            task.cancel()
            if manager is not None:
                await manager.interrupt_all()
            await asyncio.to_thread(supervisor.stop_all)

    app = FastAPI(
        title="FCC+", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )

    def error(message: str, status: int = 400) -> JSONResponse:
        return JSONResponse({"ok": False, "message": message}, status_code=status)

    if manager is not None and bus is not None:
        app.include_router(
            build_router(manager, bus, service, supervisor, store, plugins)
        )

    @app.get("/", dependencies=[Depends(require_local)])
    async def root() -> RedirectResponse:
        return RedirectResponse(
            "/app" if load_state().assistant_termine else "/assistant"
        )

    @app.get("/assistant", dependencies=[Depends(require_local)])
    async def assistant_page() -> HTMLResponse:
        return HTMLResponse(page_html(), headers={"Cache-Control": "no-store"})

    @app.get("/api/etat", dependencies=[Depends(require_local)])
    async def overview() -> JSONResponse:
        return JSONResponse(await asyncio.to_thread(service.overview))

    @app.post("/api/etapes/{step_id}/verifier", dependencies=[Depends(require_action)])
    async def verify(
        step_id: str, payload: Annotated[JsonObject | None, Body()] = None
    ) -> JSONResponse:
        try:
            result = await asyncio.to_thread(service.verify, step_id, payload or {})
        except AssistantError as exc:
            return error(str(exc))
        return JSONResponse(result.to_json())

    @app.post("/api/etapes/{step_id}/passer", dependencies=[Depends(require_action)])
    async def skip(step_id: str) -> JSONResponse:
        try:
            warning = await asyncio.to_thread(service.skip, step_id)
        except AssistantError as exc:
            return error(str(exc))
        return JSONResponse({"ok": True, "message": warning})

    @app.post("/api/outils/{tool_id}/installer", dependencies=[Depends(require_action)])
    async def install_tool(tool_id: str) -> JSONResponse:
        try:
            message = await asyncio.to_thread(service.install_tool, tool_id)
        except AssistantError as exc:
            return error(str(exc))
        return JSONResponse({"ok": True, "message": message})

    @app.get("/api/export", dependencies=[Depends(require_local)])
    async def export() -> Response:
        return Response(
            await asyncio.to_thread(service.export),
            media_type="application/json",
            headers={
                "Content-Disposition": 'attachment; filename="fccplus-configuration.json"'
            },
        )

    return app
