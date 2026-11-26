"""Serveur web de FCC+ (assistant d'installation ; interface de la phase 3 plus tard).

Il n'écoute que sur 127.0.0.1. Chaque requête doit venir de cette machine
(adresse et en-tête Host locaux), et chaque action doit porter l'en-tête
``X-FCCPlus`` : une page d'un autre site ne peut donc pas déclencher
d'action (protection contre les requêtes intersites).
"""

import asyncio
import ipaddress
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import resources
from typing import Annotated

from fastapi import Body, Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from loguru import logger

from free_claude_code.core.json_types import JsonObject

from .assistant.catalog import fetch_catalog, weekly_check
from .assistant.service import AssistantError, AssistantService
from .config import load_plus_config
from .installation import load_state, save_state
from .keychain import NVIDIA_KEY, SecretStore
from .supervisor import Supervisor

ACTION_HEADER = "x-fccplus"
CATALOG_CHECK_INTERVAL = 6 * 3600


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    host = host.strip("[]").split("%")[0]
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def require_local(request: Request) -> None:
    client = request.client.host if request.client else None
    host_header = request.headers.get("host", "").rsplit(":", 1)[0]
    if not _is_loopback(client) or not _is_loopback(host_header):
        raise HTTPException(
            status_code=403, detail="FCC+ n'est accessible que depuis ce Mac."
        )


def require_action(request: Request) -> None:
    require_local(request)
    if request.headers.get(ACTION_HEADER) != "1":
        raise HTTPException(
            status_code=403, detail="Action refusée (en-tête manquant)."
        )


def page_html() -> str:
    return (
        resources.files("free_claude_code.plus.assistant")
        .joinpath("page.html")
        .read_text(encoding="utf-8")
    )


def create_app(
    service: AssistantService, supervisor: Supervisor, store: SecretStore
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
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(catalog_loop())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.to_thread(supervisor.stop_all)

    app = FastAPI(
        title="FCC+", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )

    def error(message: str, status: int = 400) -> JSONResponse:
        return JSONResponse({"ok": False, "message": message}, status_code=status)

    @app.get("/", dependencies=[Depends(require_local)])
    async def root() -> RedirectResponse:
        return RedirectResponse("/assistant")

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
