"""Gestionnaire de sessions Claude Code (avec un faux client) et traduction des messages."""

import asyncio
from collections.abc import AsyncIterable, AsyncIterator
from pathlib import Path
from typing import ClassVar

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TaskNotificationMessage,
    TaskStartedMessage,
    TextBlock,
    ToolPermissionContext,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from free_claude_code.core.json_types import JsonObject
from free_claude_code.plus.app.describe import (
    convert_blocks,
    is_tool_result_only,
    tool_summary,
)
from free_claude_code.plus.app.events import EventBus
from free_claude_code.plus.app.sessions import Attachment, Decision, SessionManager


def test_tool_summaries_are_in_french() -> None:
    assert (
        tool_summary("Edit", {"file_path": "/a/b/c/d/ventes.ts"})
        == "Modification de c/d/ventes.ts"
    )
    assert (
        tool_summary("Bash", {"command": "npm test", "description": "Lance les tests"})
        == "Commande : Lance les tests"
    )
    assert tool_summary("Grep", {"pattern": "TODO"}) == "Recherche de « TODO »"
    assert tool_summary("Inconnu", {}) == "Outil Inconnu"


def test_convert_blocks_keeps_diff_and_previews() -> None:
    blocks = convert_blocks(
        [
            {"type": "text", "text": "Je modifie le fichier."},
            {
                "type": "tool_use",
                "id": "t1",
                "name": "Edit",
                "input": {
                    "file_path": "/p/x.py",
                    "old_string": "a = 1",
                    "new_string": "a = 2",
                },
            },
            {
                "type": "tool_result",
                "tool_use_id": "t1",
                "content": "ok" * 500,
                "is_error": False,
            },
            {"type": "thinking", "thinking": "..."},
        ]
    )
    assert [b["k"] for b in blocks] == ["texte", "outil", "resultat"]
    assert blocks[1]["diff"] == {
        "fichier": "/p/x.py",
        "avant": "a = 1",
        "apres": "a = 2",
    }
    assert len(str(blocks[2]["apercu"])) == 600
    assert is_tool_result_only([{"type": "tool_result", "tool_use_id": "t1"}])
    assert not is_tool_result_only([{"type": "text", "text": "x"}])


def test_event_bus_drops_slow_subscribers() -> None:
    bus = EventBus()
    queue = bus.subscribe()
    bus.publish({"a": 1})
    assert queue.get_nowait() == {"a": 1}
    for i in range(2100):
        bus.publish({"i": i})
    assert bus.subscribers == 0


def _no_env() -> dict[str, str]:
    return {}


class FakeClient:
    """Rejoue une suite de messages du SDK ; peut demander une autorisation."""

    script: ClassVar[list[object]] = []
    ask_permission: ClassVar[bool] = False
    instances: ClassVar[list[FakeClient]] = []

    def __init__(self, options: ClaudeAgentOptions) -> None:
        self.options = options
        self.prompt: list[dict[str, object]] = []
        self.connected = False
        self.permission_result: object = None
        FakeClient.instances.append(self)

    async def connect(self) -> None:
        self.connected = True

    async def query(self, prompt: AsyncIterable[dict[str, object]]) -> None:
        self.prompt = [message async for message in prompt]

    async def receive_messages(self) -> AsyncIterator[object]:
        if FakeClient.ask_permission:
            handler = self.options.can_use_tool
            assert handler is not None
            self.permission_result = await handler(
                "Bash", {"command": "npm test"}, ToolPermissionContext()
            )
        for message in FakeClient.script:
            yield message

    async def interrupt(self) -> None: ...

    async def stop_task(self, task_id: str) -> None: ...

    async def disconnect(self) -> None:
        self.connected = False


def _reset(script: list[object], *, ask_permission: bool) -> None:
    FakeClient.script = script
    FakeClient.ask_permission = ask_permission
    FakeClient.instances = []


SCRIPT: list[object] = [
    SystemMessage(subtype="init", data={"session_id": "sess-123"}),
    StreamEvent(
        uuid="u",
        session_id="sess-123",
        event={
            "type": "content_block_delta",
            "delta": {"type": "text_delta", "text": "Bon"},
        },
    ),
    AssistantMessage(
        content=[
            TextBlock(text="Bonjour"),
            ToolUseBlock(
                id="t1", name="Write", input={"file_path": "/p/a.txt", "content": "x"}
            ),
        ],
        model="m",
    ),
    UserMessage(
        content=[ToolResultBlock(tool_use_id="t1", content="fait", is_error=False)]
    ),
    TaskStartedMessage(
        subtype="task_started",
        data={},
        task_id="k1",
        description="Écrit les tests",
        uuid="u2",
        session_id="sess-123",
        task_type="general-purpose",
    ),
    TaskNotificationMessage(
        subtype="task_notification",
        data={},
        task_id="k1",
        status="completed",
        output_file="",
        summary="",
        uuid="u3",
        session_id="sess-123",
    ),
    ResultMessage(
        subtype="success",
        duration_ms=1,
        duration_api_ms=1,
        is_error=False,
        num_turns=1,
        session_id="sess-123",
        result="Terminé",
    ),
]


async def _collect_until_done(
    bus_queue: asyncio.Queue[JsonObject], manager: SessionManager, key: str
) -> list[JsonObject]:
    live = manager.live[key]
    assert live.task is not None
    await asyncio.wait_for(live.task, 5)
    events: list[JsonObject] = []
    while not bus_queue.empty():
        events.append(bus_queue.get_nowait())
    return events


@pytest.mark.asyncio
async def test_session_streams_translated_events(tmp_path: Path) -> None:
    _reset(SCRIPT, ask_permission=False)
    bus = EventBus()
    queue = bus.subscribe()
    manager = SessionManager(
        bus, lambda: {"ANTHROPIC_BASE_URL": "http://x"}, client_factory=FakeClient
    )
    key = await manager.send(project=str(tmp_path), prompt="Crée a.txt\nsecond ligne")
    events = await _collect_until_done(queue, manager, key)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "session" and kinds[-1] == "session"
    assert {"texte", "message", "agents", "fin"} <= set(kinds)
    assert any(e["type"] == "texte" and e["delta"] == "Bon" for e in events)
    agents = [e for e in events if e["type"] == "agents"][-1]["agents"]
    assert agents == [
        {
            "id": "k1",
            "nom": "Sous-agent",
            "tache": "Écrit les tests",
            "statut": "Terminé",
            "outil": "",
        }
    ]
    live = manager.live[key]
    assert live.session_id == "sess-123" and live.status == "termine"
    assert live.title == "Crée a.txt"
    client = FakeClient.instances[0]
    assert not client.connected
    assert client.options.cwd == str(tmp_path) and client.options.env == {
        "ANTHROPIC_BASE_URL": "http://x"
    }


@pytest.mark.asyncio
async def test_follow_up_resumes_same_session(tmp_path: Path) -> None:
    _reset(SCRIPT, ask_permission=False)
    bus = EventBus()
    queue = bus.subscribe()
    manager = SessionManager(bus, _no_env, client_factory=FakeClient)
    key = await manager.send(project=str(tmp_path), prompt="un")
    await _collect_until_done(queue, manager, key)
    await manager.send(project=str(tmp_path), prompt="deux", session_key=key)
    await _collect_until_done(queue, manager, key)
    assert FakeClient.instances[0].options.resume is None
    assert FakeClient.instances[1].options.resume == "sess-123"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("decision", "expected"),
    [("deny", PermissionResultDeny), ("once", PermissionResultAllow)],
)
async def test_permission_question_waits_for_user(
    tmp_path: Path, decision: Decision, expected: type
) -> None:
    _reset(SCRIPT[-1:], ask_permission=True)
    bus = EventBus()
    queue = bus.subscribe()
    manager = SessionManager(bus, _no_env, client_factory=FakeClient)
    key = await manager.send(project=str(tmp_path), prompt="teste")
    question: JsonObject | None = None
    for _ in range(50):
        event = await asyncio.wait_for(queue.get(), 5)
        if event["type"] == "permission":
            question = event
            break
    assert question is not None
    assert question["titre"] == "Claude Code veut lancer une commande"
    assert question["commande"] == "npm test"
    assert manager.answer_permission(key, str(question["id"]), decision)
    await _collect_until_done(queue, manager, key)
    result = FakeClient.instances[0].permission_result
    assert isinstance(result, expected)
    if isinstance(result, PermissionResultDeny):
        assert result.interrupt is True
        assert manager.live[key].status == "interrompu"
    assert not manager.answer_permission(key, str(question["id"]), "once")


@pytest.mark.asyncio
async def test_images_are_sent_as_image_blocks(tmp_path: Path) -> None:
    _reset(SCRIPT[-1:], ask_permission=False)
    bus = EventBus()
    manager = SessionManager(bus, _no_env, client_factory=FakeClient)
    key = await manager.send(
        project=str(tmp_path),
        prompt="décris",
        attachments=[
            Attachment(name="capture.png", media_type="image/png", data_b64="iVBO"),
            Attachment(
                name="notes.txt", media_type="text/plain", path="/p/.fccplus/notes.txt"
            ),
        ],
    )
    task = manager.live[key].task
    assert task is not None
    await asyncio.wait_for(task, 5)
    message = FakeClient.instances[0].prompt[0]["message"]
    assert isinstance(message, dict)
    content = message["content"]
    assert (
        content[0]["type"] == "text" and "/p/.fccplus/notes.txt" in content[0]["text"]
    )
    assert content[1] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": "iVBO"},
    }


@pytest.mark.asyncio
async def test_missing_project_and_busy_session_are_refused(tmp_path: Path) -> None:
    manager = SessionManager(EventBus(), _no_env, client_factory=FakeClient)
    with pytest.raises(ValueError, match="n'existe pas"):
        await manager.send(project=str(tmp_path / "absent"), prompt="x")


@pytest.mark.asyncio
async def test_stopped_task_is_not_reported_as_error(tmp_path: Path) -> None:
    error_result = ResultMessage(
        subtype="error_during_execution",
        duration_ms=1,
        duration_api_ms=1,
        is_error=True,
        num_turns=1,
        session_id="s",
    )
    _reset([error_result], ask_permission=False)
    bus = EventBus()
    queue = bus.subscribe()
    manager = SessionManager(bus, _no_env, client_factory=FakeClient)
    key = await manager.send(project=str(tmp_path), prompt="x")
    manager.live[key].status = "interrompu"
    events = await _collect_until_done(queue, manager, key)
    fin = next(e for e in events if e["type"] == "fin")
    assert fin["ok"] is True and fin["arretee"] is True
    assert manager.live[key].status == "interrompu"
