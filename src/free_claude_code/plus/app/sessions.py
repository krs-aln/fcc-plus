"""Sessions Claude Code pilotées par l'interface FCC+ (Claude Agent SDK).

Une « session » est une conversation Claude Code dans un dossier de projet.
Chaque message de l'utilisateur ouvre Claude Code (reprise de la session si
elle existe), relaie la réponse en flux vers l'interface, puis le referme :
aucun processus ne reste en mémoire entre deux messages.

Les demandes d'autorisation de Claude Code (modifier un fichier, lancer une
commande…) deviennent des questions dans l'interface ; la réponse de
l'utilisateur est renvoyée à Claude Code.
"""

import asyncio
import contextlib
import dataclasses
import json
import uuid
from collections.abc import AsyncIterable, AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from claude_agent_sdk import (
    AssistantMessage,
    CanUseTool,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    SDKSessionInfo,
    StreamEvent,
    SystemMessage,
    TaskNotificationMessage,
    TaskProgressMessage,
    TaskStartedMessage,
    TaskUpdatedMessage,
    TextBlock,
    ToolPermissionContext,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
    get_session_messages,
    list_sessions,
)
from loguru import logger

from free_claude_code.core.json_types import JsonObject, JsonValue, load_json_value

from ..json_access import arr, obj, text
from .describe import convert_blocks, is_tool_result_only, tool_summary
from .events import EventBus
from .team import TeamSetup, agent_label

# Durée maximale d'une tâche (agents en arrière-plan compris).
MAX_TASK_SECONDS = 45 * 60

type Decision = Literal["once", "always", "deny"]
type SessionStatus = Literal["en_cours", "termine", "erreur", "interrompu"]

# Noms des types de sous-agents (complétés en phase 4 avec l'équipe d'agents).
AGENT_NAMES = {
    "general-purpose": "Sous-agent",
    "Explore": "Explorateur",
    "Plan": "Planificateur",
}


def as_json(value: object) -> JsonValue:
    """Copie JSON typée d'une valeur venant du SDK."""
    return load_json_value(json.dumps(value, ensure_ascii=False, default=str))


class SessionClient(Protocol):
    """Ce que le gestionnaire utilise du client Claude Code (remplaçable en test)."""

    async def connect(self) -> None: ...
    async def query(self, prompt: AsyncIterable[dict[str, object]]) -> None: ...
    def receive_messages(self) -> AsyncIterator[object]: ...
    async def interrupt(self) -> None: ...
    async def stop_task(self, task_id: str) -> None: ...
    async def disconnect(self) -> None: ...


@dataclass(slots=True)
class Attachment:
    """Pièce jointe : une image (envoyée au modèle de vision) ou un fichier."""

    name: str
    media_type: str
    data_b64: str = ""
    path: str = ""


@dataclass(slots=True)
class PendingPermission:
    id: str
    future: asyncio.Future[Decision]
    payload: JsonObject


@dataclass(slots=True)
class LiveSession:
    key: str
    project: str
    title: str
    session_id: str = ""
    status: SessionStatus = "en_cours"
    client: SessionClient | None = None
    task: asyncio.Task[None] | None = None
    permissions: dict[str, PendingPermission] = field(default_factory=dict)
    agents: dict[str, JsonObject] = field(default_factory=dict)
    agent_types: dict[str, str] = field(default_factory=dict)
    team: bool = False

    def running_agents(self) -> int:
        return sum(
            1 for agent in self.agents.values() if agent.get("statut") == "En cours"
        )

    def to_json(self) -> JsonObject:
        return {
            "cle": self.key,
            "session_id": self.session_id,
            "projet": self.project,
            "titre": self.title,
            "statut": self.status,
            "permissions": [p.payload for p in self.permissions.values()],
            "agents": list(self.agents.values()),
            "equipe": self.team,
        }


def _title(prompt: str) -> str:
    line = prompt.strip().splitlines()[0] if prompt.strip() else "Nouvelle tâche"
    return line[:80]


def permission_payload(
    key: str, perm_id: str, tool: str, tool_input: JsonValue, context_title: str
) -> JsonObject:
    data = obj(tool_input)
    return {
        "type": "permission",
        "cle": key,
        "id": perm_id,
        "outil": tool,
        "titre": context_title or _permission_title(tool),
        "resume": tool_summary(tool, tool_input),
        "commande": text(data.get("command")),
        "fichier": text(data.get("file_path")),
    }


def _permission_title(tool: str) -> str:
    if tool == "Bash":
        return "Claude Code veut lancer une commande"
    if tool in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        return "Claude Code veut modifier un fichier"
    if tool in ("WebFetch", "WebSearch"):
        return "Claude Code veut consulter Internet"
    return f"Claude Code veut utiliser l'outil {tool}"


class SessionManager:
    def __init__(
        self,
        bus: EventBus,
        env_provider: Callable[[], dict[str, str]],
        *,
        cli_path: str | None = None,
        client_factory: Callable[[ClaudeAgentOptions], SessionClient] = ClaudeSDKClient,
        team_provider: Callable[[str], TeamSetup | None] | None = None,
    ) -> None:
        self._bus = bus
        self._env = env_provider
        self._team = team_provider
        self._cli_path = cli_path
        self._client_factory = client_factory
        self.live: dict[str, LiveSession] = {}

    # ------------------------------------------------------------- envoi

    async def send(
        self,
        *,
        project: str,
        prompt: str,
        session_key: str | None = None,
        attachments: list[Attachment] | None = None,
        model: str | None = None,
    ) -> str:
        """Envoie un message ; renvoie la clé de la session (nouvelle ou reprise)."""
        if not Path(project).is_dir():
            raise ValueError(f"Le dossier de projet {project} n'existe pas.")
        existing = self.live.get(session_key or "")
        if (
            existing is not None
            and existing.task is not None
            and not existing.task.done()
        ):
            raise ValueError(
                "Claude Code travaille encore sur cette tâche : attends la fin ou arrête-le."
            )
        key = session_key or f"nouvelle-{uuid.uuid4().hex[:12]}"
        live = existing or LiveSession(key=key, project=project, title=_title(prompt))
        if existing is None and session_key and not session_key.startswith("nouvelle-"):
            live.session_id = session_key
        live.status = "en_cours"
        live.agents.clear()
        self.live[key] = live
        self._publish(live, {"type": "session"} | live.to_json())
        self._publish(
            live,
            {
                "type": "message",
                "role": "user",
                "blocs": [{"k": "texte", "texte": prompt}]
                + [{"k": "piece", "nom": a.name} for a in attachments or []],
            },
        )
        live.task = asyncio.create_task(
            self._run(live, prompt, attachments or [], model), name=f"fccplus-{key}"
        )
        return key

    def _options(self, live: LiveSession, model: str | None) -> ClaudeAgentOptions:
        team = self._team(live.project) if self._team else None
        live.team = team is not None
        env = self._env()
        options = ClaudeAgentOptions(
            cwd=live.project,
            env=env,
            resume=live.session_id or None,
            include_partial_messages=True,
            can_use_tool=self._permission_handler(live),
            permission_mode="default",
            setting_sources=["user", "project", "local"],
            model=model or None,
            cli_path=self._cli_path,
        )
        if team is not None:
            options.plugins = [
                {"type": "local", "path": p["path"]} for p in team.plugins
            ]
            options.extra_args = dict(team.extra_args)
            options.settings = team.settings
            options.env = {**env, **team.env}
        return options

    async def _prompt_stream(
        self, prompt: str, attachments: list[Attachment]
    ) -> AsyncIterator[dict[str, object]]:
        content: list[dict[str, object]] = []
        files = [a for a in attachments if a.path and not a.data_b64]
        note = ""
        if files:
            note = "\n\nPièces jointes (dans le projet) :\n" + "\n".join(
                f"- {a.path}" for a in files
            )
        content.append({"type": "text", "text": prompt + note})
        content.extend(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": item.media_type,
                    "data": item.data_b64,
                },
            }
            for item in attachments
            if item.data_b64
        )
        yield {
            "type": "user",
            "message": {"role": "user", "content": content},
            "parent_tool_use_id": None,
        }

    async def _run(
        self,
        live: LiveSession,
        prompt: str,
        attachments: list[Attachment],
        model: str | None,
    ) -> None:
        client = self._client_factory(self._options(live, model))
        live.client = client
        try:
            await client.connect()
            await client.query(self._prompt_stream(prompt, attachments))
            # On écoute jusqu'à la fin de la réponse ET de tous les agents lancés
            # en arrière-plan (le chef de projet reprend quand ils finissent).
            async with asyncio.timeout(MAX_TASK_SECONDS):
                async for message in client.receive_messages():
                    if self._handle(live, message):
                        break
            if live.status == "en_cours":
                live.status = "termine"
        except TimeoutError:
            live.status = "erreur"
            self._publish(
                live,
                {
                    "type": "erreur",
                    "message": "La tâche a dépassé 45 minutes : elle a été arrêtée.",
                },
            )
        except asyncio.CancelledError:
            live.status = "interrompu"
            raise
        except Exception as error:
            logger.exception("FCC+ : session {} en erreur", live.key)
            live.status = "erreur"
            self._publish(
                live,
                {"type": "erreur", "message": f"Claude Code s'est arrêté : {error}"},
            )
        finally:
            for pending in live.permissions.values():
                if not pending.future.done():
                    pending.future.set_result("deny")
            live.permissions.clear()
            live.client = None
            with contextlib.suppress(Exception):
                await client.disconnect()
            self._publish(live, {"type": "session"} | live.to_json())

    # ---------------------------------------------------------- messages

    def _handle(self, live: LiveSession, message: object) -> bool:
        """Traite un message ; vrai quand la tâche est entièrement finie."""
        match message:
            case SystemMessage(subtype="init", data=data):
                session_id = text(obj(as_json(data)).get("session_id"))
                if session_id and session_id != live.session_id:
                    live.session_id = session_id
                    self._publish(live, {"type": "session"} | live.to_json())
            case StreamEvent(event=event, parent_tool_use_id=None):
                delta = obj(obj(as_json(event)).get("delta"))
                if delta.get("type") == "text_delta":
                    self._publish(
                        live, {"type": "texte", "delta": text(delta.get("text"))}
                    )
            case AssistantMessage(content=content, parent_tool_use_id=parent):
                raw = _raw_blocks(content)
                for block in arr(raw):
                    data = obj(block)
                    if data.get("type") == "tool_use" and data.get("name") in (
                        "Agent",
                        "Task",
                    ):
                        live.agent_types[text(data.get("id"))] = text(
                            obj(data.get("input")).get("subagent_type")
                        )
                blocks = convert_blocks(raw)
                if blocks:
                    self._publish(
                        live,
                        {
                            "type": "message",
                            "role": "assistant",
                            "blocs": blocks,
                            "sous_agent": parent or "",
                        },
                    )
            case UserMessage(content=content, parent_tool_use_id=parent):
                raw = _raw_blocks(content) if not isinstance(content, str) else content
                if is_tool_result_only(raw):
                    self._publish(
                        live,
                        {
                            "type": "message",
                            "role": "outil",
                            "blocs": convert_blocks(raw),
                            "sous_agent": parent or "",
                        },
                    )
            case TaskStartedMessage(
                task_id=task_id,
                description=description,
                task_type=task_type,
                tool_use_id=tool_use_id,
            ):
                kind = live.agent_types.get(tool_use_id or "") or task_type or ""
                live.agents[task_id] = {
                    "id": task_id,
                    "nom": AGENT_NAMES.get(kind) or agent_label(kind),
                    "tache": description,
                    "statut": "En cours",
                    "outil": "",
                }
                self._publish_agents(live)
            case TaskProgressMessage(task_id=task_id, last_tool_name=tool):
                agent = live.agents.get(task_id)
                if agent is not None:
                    agent["outil"] = tool or ""
                    self._publish_agents(live)
            case (
                TaskUpdatedMessage(task_id=task_id, status=status)
                | TaskNotificationMessage(task_id=task_id, status=status)
            ):
                agent = live.agents.get(task_id)
                if agent is not None and status:
                    agent["statut"] = _agent_status(str(status))
                    self._publish_agents(live)
            case ResultMessage(is_error=is_error, result=result, session_id=session_id):
                live.session_id = session_id or live.session_id
                if live.status == "interrompu":
                    # Arrêt voulu par l'utilisateur (bouton Arrêter ou Refuser) :
                    # ce n'est pas une erreur.
                    self._publish(
                        live,
                        {"type": "fin", "ok": True, "arretee": True, "message": ""},
                    )
                    return True
                if live.running_agents():
                    # Des agents travaillent encore en arrière-plan : le chef de
                    # projet reprendra quand ils auront fini.
                    return False
                live.status = "erreur" if is_error else "termine"
                self._publish(
                    live,
                    {"type": "fin", "ok": not is_error, "message": result or ""},
                )
                return True
            case _:
                pass
        return False

    def _publish_agents(self, live: LiveSession) -> None:
        self._publish(live, {"type": "agents", "agents": list(live.agents.values())})

    def _publish(self, live: LiveSession, event: JsonObject) -> None:
        self._bus.publish({"cle": live.key, **event})

    # ------------------------------------------------------- autorisations

    def _permission_handler(self, live: LiveSession) -> CanUseTool:
        async def handle(
            tool: str, tool_input: Mapping[str, object], context: ToolPermissionContext
        ) -> PermissionResultAllow | PermissionResultDeny:
            perm_id = uuid.uuid4().hex[:12]
            future: asyncio.Future[Decision] = (
                asyncio.get_running_loop().create_future()
            )
            payload = permission_payload(
                live.key, perm_id, tool, as_json(dict(tool_input)), context.title or ""
            )
            live.permissions[perm_id] = PendingPermission(perm_id, future, payload)
            self._bus.publish(payload)
            try:
                decision = await future
            finally:
                live.permissions.pop(perm_id, None)
                self._bus.publish(
                    {"type": "permission_reglee", "cle": live.key, "id": perm_id}
                )
            if decision == "deny":
                # « Refuser » arrête l'action et rend la main à l'utilisateur,
                # plutôt que de laisser le modèle tenter autre chose tout seul.
                live.status = "interrompu"
                return PermissionResultDeny(
                    message="L'utilisateur a refusé cette action et reprend la main.",
                    interrupt=True,
                )
            if decision == "always" and context.suggestions:
                return PermissionResultAllow(updated_permissions=context.suggestions)
            return PermissionResultAllow()

        return handle

    def answer_permission(self, key: str, perm_id: str, decision: Decision) -> bool:
        live = self.live.get(key)
        pending = live.permissions.get(perm_id) if live else None
        if pending is None or pending.future.done():
            return False
        pending.future.set_result(decision)
        return True

    # ------------------------------------------------------------ arrêts

    async def interrupt(self, key: str) -> bool:
        live = self.live.get(key)
        if live is None or live.client is None:
            return False
        await live.client.interrupt()
        live.status = "interrompu"
        return True

    async def stop_agent(self, key: str, task_id: str) -> bool:
        live = self.live.get(key)
        if live is None or live.client is None:
            return False
        await live.client.stop_task(task_id)
        return True

    async def interrupt_all(self) -> int:
        count = 0
        for key in list(self.live):
            if await self.interrupt(key):
                count += 1
        return count

    # --------------------------------------------------------- historique

    def history(self, project: str, limit: int = 50) -> list[JsonObject]:
        """Conversations passées de ce projet (les plus récentes d'abord)."""
        infos: list[SDKSessionInfo] = []
        with contextlib.suppress(Exception):
            infos = list_sessions(directory=project, limit=limit)
        items: list[JsonObject] = [
            {
                "cle": info.session_id,
                "session_id": info.session_id,
                "titre": (
                    info.custom_title
                    or info.summary
                    or info.first_prompt
                    or "Sans titre"
                )[:80],
                "modifie": info.last_modified,
                "projet": project,
            }
            for info in infos
        ]
        live_ids = {item["session_id"] for item in items}
        for live in self.live.values():
            if live.project == project and live.session_id not in live_ids:
                items.insert(0, {**live.to_json(), "modifie": 0})
        return items

    def transcript(self, session_id: str, project: str) -> list[JsonObject]:
        """Messages d'une conversation passée, déjà traduits pour l'interface."""
        messages: list[JsonObject] = []
        for item in get_session_messages(session_id, directory=project):
            if item.parent_tool_use_id:
                continue
            data = obj(obj(as_json(dataclasses.asdict(item))).get("message"))
            content = data.get("content")
            role = text(data.get("role")) or item.type
            if role == "user" and is_tool_result_only(content):
                role = "outil"
            blocks = convert_blocks(content)
            if blocks:
                messages.append({"role": role, "blocs": blocks})
        return messages


def _agent_status(status: str) -> str:
    return {
        "completed": "Terminé",
        "failed": "Échec",
        "killed": "Arrêté",
        "stopped": "Arrêté",
        "running": "En cours",
    }.get(status, status)


def _raw_blocks(content: object) -> JsonValue:
    """Blocs du SDK (objets) -> format brut de l'API."""
    raw: list[JsonValue] = []
    if not isinstance(content, list):
        return []
    for block in content:
        match block:
            case TextBlock(text=value):
                raw.append({"type": "text", "text": value})
            case ToolUseBlock(id=block_id, name=name, input=tool_input):
                raw.append(
                    {
                        "type": "tool_use",
                        "id": block_id,
                        "name": name,
                        "input": as_json(tool_input),
                    }
                )
            case ToolResultBlock(tool_use_id=tool_id, content=body, is_error=is_error):
                raw.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_id,
                        "content": as_json(body),
                        "is_error": bool(is_error),
                    }
                )
            case _:
                pass
    return raw
