"""Équipe d'agents (phase 4a) : plugin, options des sessions, fin après les agents."""

import asyncio
import subprocess
from pathlib import Path

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    TaskNotificationMessage,
    TaskStartedMessage,
    ToolUseBlock,
)

from free_claude_code.core.json_types import JsonObject
from free_claude_code.plus.app import team
from free_claude_code.plus.app.events import EventBus
from free_claude_code.plus.app.sessions import SessionManager
from free_claude_code.plus.json_access import field
from tests.plus.phase3.test_sessions import FakeClient, _no_env, _reset

AGENTS = (
    "chef-de-projet",
    "architecte",
    "codeur",
    "testeur",
    "relecteur",
    "analyste-visuel",
)


def _repo(path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "a.txt").write_text("x")
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t.invalid",
            "commit",
            "-qm",
            "init",
        ],
        check=True,
    )
    return path


def test_plugin_ships_six_french_agents_with_expected_levels() -> None:
    folder = team.plugin_dir()
    assert (folder / ".claude-plugin" / "plugin.json").is_file()
    levels = {}
    for name in AGENTS:
        text = (folder / "agents" / f"{name}.md").read_text(encoding="utf-8")
        assert f"name: {name}" in text
        assert "équipe FCC+" in text  # repère utilisé par le routage FCC+
        levels[name] = next(
            line.split(":")[1].strip()
            for line in text.splitlines()
            if line.startswith("model:")
        )
    assert levels == {
        "chef-de-projet": "opus",
        "architecte": "opus",
        "codeur": "sonnet",
        "testeur": "haiku",
        "relecteur": "opus",
        "analyste-visuel": "sonnet",
    }
    assert "isolation: worktree" in (folder / "agents" / "codeur.md").read_text(
        encoding="utf-8"
    )


def test_team_needs_git_and_sets_options(tmp_path: Path) -> None:
    assert team.team_setup(str(tmp_path), 3) is None
    setup = team.team_setup(str(_repo(tmp_path)), 2)
    assert setup is not None
    assert setup.extra_args == {"agent": "fccplus-equipe:chef-de-projet"}
    assert '"baseRef": "head"' in setup.settings
    assert setup.env["CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"] == "2"
    assert setup.env["GIT_AUTHOR_NAME"] == "FCC+ (agent)"


def test_agent_labels() -> None:
    assert team.agent_label("fccplus-equipe:analyste-visuel") == "Analyste visuel"
    assert team.agent_label("general-purpose") == "General purpose"


def test_init_git_protects_secrets(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("CLE=secret")
    (tmp_path / "app.py").write_text("print(1)")
    assert "activé" in team.init_git(str(tmp_path))
    assert team.is_git_repo(str(tmp_path))
    tracked = subprocess.run(
        ["git", "-C", str(tmp_path), "ls-files"], capture_output=True, text=True
    ).stdout
    assert "app.py" in tracked and ".env" not in tracked.split()
    assert "déjà" in team.init_git(str(tmp_path))


@pytest.mark.asyncio
async def test_session_waits_for_background_agents(tmp_path: Path) -> None:
    def result(n: int) -> ResultMessage:
        return ResultMessage(
            subtype="success",
            duration_ms=1,
            duration_api_ms=1,
            is_error=False,
            num_turns=n,
            session_id="s",
            result=f"fin {n}",
        )

    script: list[object] = [
        AssistantMessage(
            content=[
                ToolUseBlock(
                    id="u1",
                    name="Agent",
                    input={
                        "subagent_type": "fccplus-equipe:codeur",
                        "description": "x",
                    },
                )
            ],
            model="m",
        ),
        TaskStartedMessage(
            subtype="task_started",
            data={},
            task_id="k1",
            description="Ajoute soustraire",
            uuid="a",
            session_id="s",
            task_type="local_agent",
            tool_use_id="u1",
        ),
        result(1),  # le chef rend la main pendant que le codeur travaille
        TaskNotificationMessage(
            subtype="task_notification",
            data={},
            task_id="k1",
            status="completed",
            output_file="",
            summary="",
            uuid="b",
            session_id="s",
        ),
        result(2),
    ]
    _reset(script, ask_permission=False)
    bus = EventBus()
    queue = bus.subscribe()
    manager = SessionManager(
        bus,
        _no_env,
        client_factory=FakeClient,
        team_provider=lambda project: team.team_setup(project, 3),
    )
    key = await manager.send(project=str(_repo(tmp_path)), prompt="Ajoute soustraire")
    task = manager.live[key].task
    assert task is not None
    await asyncio.wait_for(task, 5)
    events: list[JsonObject] = []
    while not queue.empty():
        events.append(queue.get_nowait())
    fins = [e for e in events if e["type"] == "fin"]
    assert len(fins) == 1 and fins[0]["message"] == "fin 2"
    agents = [e for e in events if e["type"] == "agents"][-1]["agents"]
    assert field(agents, 0, "nom") == "Codeur"
    assert field(agents, 0, "statut") == "Terminé"
    options = FakeClient.instances[0].options
    assert options.extra_args == {"agent": "fccplus-equipe:chef-de-projet"}
    assert options.plugins and manager.live[key].team is True


def test_team_members_show_the_free_model_used() -> None:
    from free_claude_code.plus.config import PlusConfig

    config = PlusConfig(
        roles={
            "raisonnement": ("nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",),
            "code": ("nvidia_nim/minimaxai/minimax-m3.1-flash",),
            "rapide": ("nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b",),
            "vision": ("nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b",),
        }
    )
    members = {m["id"]: m for m in team.team_members(config)}
    assert members["chef-de-projet"]["modele"] == "Nemotron 3 Ultra"
    assert members["codeur"]["modele"] == "MiniMax M3.1 Flash"
    assert members["codeur"]["copie_separee"] == "oui"
    assert members["testeur"]["modele"] == "Nemotron 3.5 Lightning"
    assert members["analyste-visuel"]["modele"] == "Nemotron 3.5 Super VL"


def test_copy_team_into_project(tmp_path: Path) -> None:
    written = team.copy_to_project(str(tmp_path))
    assert len(written) == 6
    assert (
        (tmp_path / ".claude" / "agents" / "codeur.md")
        .read_text(encoding="utf-8")
        .startswith("---")
    )
