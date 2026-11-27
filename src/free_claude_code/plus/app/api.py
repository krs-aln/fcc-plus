"""Routes de l'application FCC+ (interface de la phase 3) et connexion en direct.

Tout est local : chaque route exige un accès depuis ce Mac ; les actions
exigent en plus l'en-tête ``X-FCCPlus`` ; la connexion en direct (WebSocket)
vérifie aussi l'origine de la page.
"""

import asyncio
import base64
import contextlib
import re
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response

from free_claude_code.config import paths
from free_claude_code.config.loader import get_settings
from free_claude_code.core.json_types import JsonObject, JsonValue

from .. import video
from ..assistant.service import AssistantError, AssistantService
from ..config import load_plus_config
from ..guards import require_action, require_local, websocket_allowed
from ..installation import load_state, save_state
from ..json_access import arr, obj, text
from ..keychain import SecretStore
from ..routing_log import recent
from ..supervisor import Supervisor
from . import settings as app_settings
from . import team, worktrees
from .events import EventBus
from .plugins import PluginError, PluginManager
from .sessions import Attachment, Decision, SessionManager

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
# Étape de l'assistant qui teste chaque fournisseur depuis les Réglages.
KEY_STEPS = {"nvidia": "nvidia", "groq": "groq", "gemini": "gemini"}


def ui_dist() -> Path:
    return Path(str(resources.files("free_claude_code.plus"))) / "ui_dist"


def _ok(**extra: JsonValue) -> JSONResponse:
    return JSONResponse({"ok": True, **extra})


def _error(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "message": message}, status_code=status)


def projects(state_projects: list[str], default: str) -> list[JsonObject]:
    paths = [p for p in dict.fromkeys([default, *state_projects]) if p]
    return [
        {
            "chemin": p,
            "nom": Path(p).name or p,
            "existe": Path(p).is_dir(),
            "git": Path(p).is_dir() and team.is_git_repo(p),
        }
        for p in paths
    ]


def save_attachment(project: str, name: str, data: bytes) -> str:
    """Range une pièce jointe dans ``<projet>/.fccplus/pieces/`` et renvoie son chemin."""
    safe = re.sub(r"[^\w.\- ]", "_", Path(name).name).strip(". ") or "piece"
    folder = Path(project) / ".fccplus" / "pieces"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / safe
    counter = 1
    while target.exists():
        target = folder / f"{target.stem}-{counter}{target.suffix}"
        counter += 1
    target.write_bytes(data)
    return str(target)


def attachments_from(project: str, raw: JsonValue) -> list[Attachment]:
    items: list[Attachment] = []
    for entry in arr(raw):
        data = obj(entry)
        name = text(data.get("nom")) or "piece"
        media_type = text(data.get("type")) or "application/octet-stream"
        encoded = text(data.get("donnees_b64"))
        try:
            content = base64.b64decode(encoded, validate=True)
        except ValueError as error:
            raise ValueError(f"Pièce jointe « {name} » illisible.") from error
        if len(content) > MAX_ATTACHMENT_BYTES:
            raise ValueError(f"Pièce jointe « {name} » trop lourde (20 Mo au plus).")
        if media_type in IMAGE_TYPES:
            items.append(Attachment(name=name, media_type=media_type, data_b64=encoded))
        else:
            items.append(
                Attachment(
                    name=name,
                    media_type=media_type,
                    path=save_attachment(project, name, content),
                )
            )
    return items


def build_router(
    manager: SessionManager,
    bus: EventBus,
    service: AssistantService,
    supervisor: Supervisor,
    store: SecretStore,
    plugins: PluginManager | None = None,
) -> APIRouter:
    router = APIRouter()
    catalog = plugins or PluginManager(
        paths.config_dir_path() / "cache" / "fccplus-plugins.json"
    )
    local = [Depends(require_local)]
    action = [Depends(require_action)]

    @router.get("/app", dependencies=local)
    @router.get("/app/", dependencies=local)
    async def app_page() -> Response:
        index = ui_dist() / "index.html"
        if not index.exists():
            return HTMLResponse(
                "<p style='font-family:sans-serif'>L'interface FCC+ n'est pas encore "
                "construite. Dans le dossier <code>fccplus-ui</code>, lance "
                "<code>npm install && npm run build</code>.</p>",
                status_code=503,
            )
        return HTMLResponse(
            index.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"}
        )

    @router.get("/app/assets/{name}", dependencies=local)
    async def app_asset(name: str) -> Response:
        folder = (ui_dist() / "assets").resolve()
        path = (folder / name).resolve()
        if path.parent != folder or not path.is_file():
            return Response(status_code=404)
        media = {
            ".js": "text/javascript",
            ".css": "text/css",
            ".svg": "image/svg+xml",
            ".woff2": "font/woff2",
        }.get(path.suffix, "application/octet-stream")
        return Response(
            path.read_bytes(),
            media_type=media,
            headers={"Cache-Control": "max-age=31536000, immutable"},
        )

    @router.get("/api/app/etat", dependencies=local)
    async def overview() -> JSONResponse:
        state = load_state()
        config = load_plus_config()
        settings = get_settings()
        return JSONResponse(
            {
                "projets": projects(state.projets, state.dossier_projet),
                "projet_courant": state.dossier_projet,
                "modeles": app_settings.model_choices(config),
                "max_agents": config.file_attente.max_simultanees if config else 3,
                "quota": app_settings.quota(
                    recent(60),
                    settings.provider_rate_limit,
                    settings.provider_rate_window,
                ),
                "fcc_actif": supervisor.fcc.running or supervisor.fcc.external,
                "assistant_termine": state.assistant_termine,
                "sessions": [live.to_json() for live in manager.live.values()],
            }
        )

    @router.get("/api/app/routage", dependencies=local)
    async def routing() -> JSONResponse:
        """Dernier modèle utilisé par type d'agent, et jauge du quota."""
        latest: dict[str, JsonValue] = {}
        for record in recent(600):
            latest[record.agent] = {
                "role": record.role,
                "modele": app_settings.model_label(record.model),
            }
        minute = recent(60)
        settings = get_settings()
        return JSONResponse(
            {
                "par_agent": latest,
                "quota": app_settings.quota(
                    minute, settings.provider_rate_limit, settings.provider_rate_window
                ),
                "secrets_masques": sum(r.secrets for r in minute),
            }
        )

    @router.get("/api/app/historique", dependencies=local)
    async def history(projet: Annotated[str, Query()]) -> JSONResponse:
        return JSONResponse(await asyncio.to_thread(manager.history, projet))

    @router.get("/api/app/conversation/{session_id}", dependencies=local)
    async def conversation(
        session_id: str, projet: Annotated[str, Query()]
    ) -> JSONResponse:
        try:
            messages = await asyncio.to_thread(manager.transcript, session_id, projet)
        except ValueError, OSError:
            return _error("Conversation introuvable.", 404)
        return JSONResponse(messages)

    @router.post("/api/app/projets", dependencies=action)
    async def add_project(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        path = Path(text(payload.get("chemin"))).expanduser()
        if not path.is_absolute() or not path.is_dir():
            return _error(
                "Ce dossier n'existe pas : indique un chemin complet, par exemple ~/Projets/mon-site."
            )
        state = load_state()
        if str(path) not in state.projets and str(path) != state.dossier_projet:
            state.projets.append(str(path))
            save_state(state)
        return _ok(chemin=str(path))

    @router.post("/api/app/envoyer", dependencies=action)
    async def send(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        project = text(payload.get("projet"))
        prompt = text(payload.get("texte")).strip()
        if not prompt:
            return _error("Écris d'abord ta demande.")
        if not (supervisor.fcc.running or supervisor.fcc.external):
            started = await asyncio.to_thread(supervisor.start_all)
            if not started:
                return _error(
                    "FCC ne démarre pas : vérifie tes clés dans les Réglages (voir ~/.fcc/logs/fcc.log).",
                    503,
                )
        try:
            attachments = attachments_from(project, payload.get("pieces"))
            key = await manager.send(
                project=project,
                prompt=prompt,
                session_key=text(payload.get("cle")) or None,
                attachments=attachments,
                model=text(payload.get("modele")) or None,
            )
        except ValueError as error:
            return _error(str(error))
        return _ok(cle=key)

    @router.post("/api/app/sessions/{key}/arreter", dependencies=action)
    async def stop(key: str) -> JSONResponse:
        return _ok(arrete=await manager.interrupt(key))

    @router.post("/api/app/arreter-tout", dependencies=action)
    async def stop_all() -> JSONResponse:
        return _ok(arretes=await manager.interrupt_all())

    @router.post(
        "/api/app/sessions/{key}/agents/{task_id}/arreter", dependencies=action
    )
    async def stop_agent(key: str, task_id: str) -> JSONResponse:
        return _ok(arrete=await manager.stop_agent(key, task_id))

    @router.post("/api/app/sessions/{key}/permissions/{perm_id}", dependencies=action)
    async def answer(
        key: str, perm_id: str, payload: Annotated[JsonObject, Body()]
    ) -> JSONResponse:
        decision: Decision
        match text(payload.get("decision")):
            case "once":
                decision = "once"
            case "always":
                decision = "always"
            case "deny":
                decision = "deny"
            case _:
                return _error("Réponse inconnue.")
        if not manager.answer_permission(key, perm_id, decision):
            return _error("Cette demande a déjà reçu une réponse.", 409)
        return _ok()

    # ------------------------------------------------------------ Réglages

    @router.get("/api/app/reglages", dependencies=local)
    async def settings_view() -> JSONResponse:
        return JSONResponse(
            await asyncio.to_thread(app_settings.settings_view, store, load_state())
        )

    @router.post("/api/app/reglages/profil", dependencies=action)
    async def set_profile(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        profile_id = text(payload.get("profil"))
        if profile_id not in app_settings.PROFILES:
            return _error("Profil inconnu.")
        app_settings.apply_profile(profile_id)
        state = load_state()
        state.profil = profile_id
        save_state(state)
        return _ok()

    @router.post("/api/app/reglages/roles/{role}", dependencies=action)
    async def set_role(
        role: str, payload: Annotated[JsonObject, Body()]
    ) -> JSONResponse:
        try:
            app_settings.set_role_models(
                role, [text(m) for m in arr(payload.get("modeles"))]
            )
        except ValueError as error:
            return _error(str(error))
        return _ok()

    @router.post("/api/app/reglages/anti-secrets", dependencies=action)
    async def set_secrets(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        try:
            app_settings.set_secrets_mode(text(payload.get("mode")))
        except ValueError as error:
            return _error(str(error))
        return _ok()

    @router.post("/api/app/reglages/agents", dependencies=action)
    async def set_agents(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        count = payload.get("max")
        try:
            app_settings.set_max_agents(count if isinstance(count, int) else 0)
        except ValueError as error:
            return _error(str(error))
        return _ok()

    @router.post("/api/app/reglages/cles/{provider}", dependencies=action)
    async def set_key(
        provider: str, payload: Annotated[JsonObject, Body()]
    ) -> JSONResponse:
        """Tester (sans clé) ou enregistrer (avec clé) : même vérification réelle que l'assistant."""
        key = text(payload.get("cle"))
        body: JsonObject = {"cle": key} if key else {"utiliser_existante": True}
        if provider in KEY_STEPS:
            step = KEY_STEPS[provider]
        elif provider == "freellmapi":
            step = "freellmapi"
            body = {"mode": load_state().freellmapi_mode or "app", **body}
        else:
            step = "autres"
            body = {"fournisseur": provider, **body}
        try:
            result = await asyncio.to_thread(service.verify, step, body)
        except AssistantError as error:
            return _error(str(error))
        return JSONResponse(result.to_json())

    # ------------------------------------------- équipe et copies des agents

    @router.get("/api/app/copies", dependencies=local)
    async def copies(projet: Annotated[str, Query()]) -> JSONResponse:
        if not Path(projet).is_dir() or not team.is_git_repo(projet):
            return JSONResponse([])
        return JSONResponse(await asyncio.to_thread(worktrees.list_copies, projet))

    @router.get("/api/app/copies/diff", dependencies=local)
    async def copy_diff(
        projet: Annotated[str, Query()], chemin: Annotated[str, Query()]
    ) -> JSONResponse:
        try:
            text_diff = await asyncio.to_thread(worktrees.diff, projet, chemin)
        except worktrees.WorktreeError as error:
            return _error(str(error), 404)
        return _ok(diff=text_diff)

    @router.post("/api/app/copies/fusionner", dependencies=action)
    async def copy_merge(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        try:
            message = await asyncio.to_thread(
                worktrees.merge,
                text(payload.get("projet")),
                text(payload.get("chemin")),
            )
        except worktrees.WorktreeError as error:
            return _error(str(error), 409)
        return _ok(message=message)

    @router.post("/api/app/copies/abandonner", dependencies=action)
    async def copy_abandon(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        try:
            message = await asyncio.to_thread(
                worktrees.abandon,
                text(payload.get("projet")),
                text(payload.get("chemin")),
            )
        except worktrees.WorktreeError as error:
            return _error(str(error), 409)
        return _ok(message=message)

    @router.post("/api/app/projets/git", dependencies=action)
    async def enable_git(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        project = text(payload.get("projet"))
        if not Path(project).is_dir():
            return _error("Ce dossier n'existe pas.")
        try:
            message = await asyncio.to_thread(team.init_git, project)
        except RuntimeError as error:
            return _error(f"Git n'a pas pu être activé : {error}")
        return _ok(message=message)

    @router.get("/api/app/equipe", dependencies=local)
    async def team_view() -> JSONResponse:
        return JSONResponse(
            {
                "active": load_state().equipe_active,
                "agents": team.team_members(load_plus_config()),
            }
        )

    @router.post("/api/app/equipe", dependencies=action)
    async def team_toggle(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        state = load_state()
        state.equipe_active = payload.get("active") is True
        save_state(state)
        return _ok(active=state.equipe_active)

    @router.post("/api/app/equipe/copier", dependencies=action)
    async def team_copy(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        project = text(payload.get("projet"))
        if not Path(project).is_dir():
            return _error("Ce dossier n'existe pas.")
        written = await asyncio.to_thread(team.copy_to_project, project)
        return _ok(
            message=f"{len(written)} agents copiés dans .claude/agents/ du projet."
        )

    # ------------------------------------------------------------- vidéo

    @router.get("/api/app/video", dependencies=local)
    async def video_view() -> JSONResponse:
        return JSONResponse(await asyncio.to_thread(video.view, load_state(), store))

    @router.post("/api/app/video", dependencies=action)
    async def video_update(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        state = load_state()
        try:
            video.update(state, payload, store)
        except video.VideoError as error:
            return _error(str(error))
        save_state(state)
        await asyncio.to_thread(video.prepare, state, store)
        return JSONResponse(await asyncio.to_thread(video.view, state, store))

    @router.post("/api/app/video/verifier", dependencies=action)
    async def video_verify() -> JSONResponse:
        ok, message = await asyncio.to_thread(video.verify)
        return JSONResponse({"ok": ok, "message": message})

    # ------------------------------------------------------------- plugins

    def known_project(project: str) -> str:
        """Seuls les projets de la barre de gauche (pas un dossier quelconque)."""
        state = load_state()
        allowed = {state.dossier_projet, *state.projets}
        return project if project in allowed and Path(project).is_dir() else ""

    async def plugin_action(work: Callable[[], str]) -> JSONResponse:
        try:
            message = await asyncio.to_thread(work)
        except PluginError as error:
            return _error(str(error), 409)
        return _ok(message=message)

    @router.get("/api/app/plugins/catalogue", dependencies=local)
    async def plugin_search(
        q: Annotated[str, Query()] = "", marketplace: Annotated[str, Query()] = ""
    ) -> JSONResponse:
        try:
            found = await asyncio.to_thread(catalog.search, q, marketplace)
        except PluginError as error:
            return _error(str(error), 503)
        return JSONResponse({"ok": True, **found})

    @router.get("/api/app/plugins/installes", dependencies=local)
    async def plugin_installed(projet: Annotated[str, Query()] = "") -> JSONResponse:
        try:
            listed = await asyncio.to_thread(catalog.installed, known_project(projet))
        except PluginError as error:
            return _error(str(error), 503)
        return _ok(plugins=listed)

    @router.get("/api/app/plugins/details", dependencies=local)
    async def plugin_details(
        id: Annotated[str, Query()], projet: Annotated[str, Query()] = ""
    ) -> JSONResponse:
        try:
            found = await asyncio.to_thread(catalog.details, id, known_project(projet))
        except PluginError as error:
            return _error(str(error), 404)
        return _ok(details=found)

    @router.post("/api/app/plugins/installer", dependencies=action)
    async def plugin_install(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        project = known_project(text(payload.get("projet")))
        everywhere = payload.get("partout") is True
        return await plugin_action(
            lambda: catalog.install(text(payload.get("id")), project, everywhere)
        )

    @router.post("/api/app/plugins/activer", dependencies=action)
    async def plugin_toggle(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        project = known_project(text(payload.get("projet")))
        enabled = payload.get("actif") is True
        return await plugin_action(
            lambda: catalog.set_enabled(text(payload.get("id")), project, enabled)
        )

    @router.post("/api/app/plugins/desinstaller", dependencies=action)
    async def plugin_uninstall(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        project = known_project(text(payload.get("projet")))
        return await plugin_action(
            lambda: catalog.uninstall(text(payload.get("id")), project)
        )

    @router.post("/api/app/plugins/actualiser", dependencies=action)
    async def plugin_refresh() -> JSONResponse:
        def work() -> str:
            found = catalog.refresh(update_marketplaces=True)
            return f"Catalogue à jour : {len(arr(found.get('plugins')))} plugins."

        return await plugin_action(work)

    @router.get("/api/app/plugins/marketplaces", dependencies=local)
    async def marketplace_list() -> JSONResponse:
        listed = await asyncio.to_thread(catalog.marketplaces)
        return _ok(marketplaces=listed)

    @router.post("/api/app/plugins/marketplaces/ajouter", dependencies=action)
    async def marketplace_add(payload: Annotated[JsonObject, Body()]) -> JSONResponse:
        return await plugin_action(
            lambda: catalog.add_marketplace(text(payload.get("source")))
        )

    @router.post("/api/app/plugins/marketplaces/retirer", dependencies=action)
    async def marketplace_remove(
        payload: Annotated[JsonObject, Body()],
    ) -> JSONResponse:
        return await plugin_action(
            lambda: catalog.remove_marketplace(text(payload.get("nom")))
        )

    # ---------------------------------------------------- connexion en direct

    @router.websocket("/api/app/flux")
    async def stream(websocket: WebSocket) -> None:
        if not websocket_allowed(websocket):
            await websocket.close(code=4403)
            return
        await websocket.accept()
        queue = bus.subscribe()
        try:
            await websocket.send_json(
                {
                    "type": "bonjour",
                    "sessions": [live.to_json() for live in manager.live.values()],
                }
            )
            while True:
                await websocket.send_json(await queue.get())
        except WebSocketDisconnect, RuntimeError:
            pass
        finally:
            bus.unsubscribe(queue)
            with contextlib.suppress(RuntimeError):
                await websocket.close()

    return router
