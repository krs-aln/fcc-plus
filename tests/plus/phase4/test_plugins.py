"""Onglet Plugins : catalogue, installation, activation par projet (faux Claude Code)."""

import json
from pathlib import Path

import pytest

from free_claude_code.core.json_types import JsonObject, load_json_value
from free_claude_code.plus.app import plugins
from free_claude_code.plus.app.plugins import CommandResult, PluginError, PluginManager
from free_claude_code.plus.json_access import arr, obj, text

NOTHING: list[JsonObject] = []
AVAILABLE = {
    "installed": NOTHING,
    "available": [
        {
            "pluginId": "outil-securite@anthropic-plugin-directory",
            "name": "outil-securite",
            "description": "Security review for your code",
            "marketplaceName": "anthropic-plugin-directory",
            "version": "1.0.0",
        },
        {
            "pluginId": "security-guidance@claude-plugins-official",
            "name": "security-guidance",
            "description": "Sécurité : conseils pendant l'écriture",
            "marketplaceName": "claude-plugins-official",
            "installCount": 900,
        },
        {
            "pluginId": "pyright-lsp@claude-plugins-official",
            "name": "pyright-lsp",
            "description": "Python type checking",
            "marketplaceName": "claude-plugins-official",
            "installCount": 5000,
        },
        {"pluginId": "--malin@x", "name": "--malin", "marketplaceName": "x"},
    ],
}

DETAILS = """watch 0.3.2
Component inventory
  Skills (1)  watch
  Agents (0)
  Hooks (1)  SessionStart  (harness-only — no model context cost)
  MCP servers (0)
  LSP servers (0)

Projected token cost
  Always-on:   ~1.2k tok   added to every session
"""


class FakeClaude:
    def __init__(self, project: str) -> None:
        self.project = project
        self.calls: list[tuple[list[str], str | None]] = []
        self.installed: list[dict[str, object]] = []
        self.fail_with: dict[str, CommandResult] = {}

    def __call__(self, args: list[str], cwd: str | None) -> CommandResult:
        self.calls.append((args, cwd))
        key = args[0]
        if key in self.fail_with:
            return self.fail_with[key]
        if args[:2] == ["list", "--json"] and "--available" in args:
            return CommandResult(0, json.dumps(AVAILABLE), "")
        if args[:2] == ["list", "--json"]:
            return CommandResult(0, json.dumps(self.installed), "")
        if key == "details":
            return CommandResult(0, DETAILS, "")
        if key == "marketplace" and args[1] == "list":
            return CommandResult(
                0,
                json.dumps(
                    [
                        {
                            "name": "claude-plugins-official",
                            "repo": "anthropics/claude-plugins-official",
                        },
                        {"name": "claude-video", "repo": "bradautomates/claude-video"},
                    ]
                ),
                "",
            )
        if key == "marketplace" and args[1] == "add":
            return CommandResult(
                0, json.dumps({"outcome": "ok", "marketplace": "communaute"}), ""
            )
        return CommandResult(0, json.dumps({"outcome": "ok"}), "")

    def commands(self) -> list[list[str]]:
        return [args for args, _ in self.calls]


@pytest.fixture
def setup(tmp_path: Path) -> tuple[PluginManager, FakeClaude, str]:
    project = tmp_path / "projet"
    project.mkdir()
    fake = FakeClaude(str(project))
    clock = [1000.0]
    manager = PluginManager(
        tmp_path / "cache" / "plugins.json", runner=fake, clock=lambda: clock[0]
    )
    return manager, fake, str(project)


def _ids(found: JsonObject) -> list[str]:
    return [text(obj(p).get("id")) for p in arr(found.get("plugins"))]


def test_catalog_is_cached_on_disk_and_sorted(
    setup: tuple[PluginManager, FakeClaude, str], tmp_path: Path
) -> None:
    manager, fake, _ = setup
    found = manager.search()
    # Officiels d'abord (les plus installés en tête), nom invalide écarté.
    assert _ids(found) == [
        "pyright-lsp@claude-plugins-official",
        "security-guidance@claude-plugins-official",
        "outil-securite@anthropic-plugin-directory",
    ]
    assert (tmp_path / "cache" / "plugins.json").is_file()
    manager.search("python")
    # Une seule lecture du catalogue : la seconde recherche lit le disque.
    assert sum(1 for c in fake.commands() if "--available" in c) == 1


def test_search_ignores_accents_and_filters_marketplace(
    setup: tuple[PluginManager, FakeClaude, str],
) -> None:
    manager, _, _ = setup
    found = manager.search("securite")
    assert _ids(found) == [
        "security-guidance@claude-plugins-official",
        "outil-securite@anthropic-plugin-directory",
    ]
    labels = {
        text(obj(m).get("nom")): obj(m).get("nombre")
        for m in arr(found["marketplaces"])
    }
    assert labels == {"claude-plugins-official": 1, "anthropic-plugin-directory": 1}
    only = manager.search("securite", "anthropic-plugin-directory")
    assert _ids(only) == ["outil-securite@anthropic-plugin-directory"]
    assert only["total"] == 1


def test_old_catalog_is_kept_when_refresh_fails(
    setup: tuple[PluginManager, FakeClaude, str],
) -> None:
    manager, fake, _ = setup
    manager.search()
    fake.fail_with["list"] = CommandResult(1, "", "réseau")
    manager._clock = lambda: 1000.0 + plugins.CATALOG_MAX_AGE + 1
    assert len(_ids(manager.search())) == 3


def test_install_scopes(setup: tuple[PluginManager, FakeClaude, str]) -> None:
    manager, fake, project = setup
    message = manager.install(
        "pyright-lsp@claude-plugins-official", project, everywhere=False
    )
    assert "ce projet" in message
    assert fake.calls[-1] == (
        ["install", "pyright-lsp@claude-plugins-official", "-s", "local", "--json"],
        project,
    )
    manager.install("pyright-lsp@claude-plugins-official", project, everywhere=True)
    assert fake.calls[-1][0][3] == "user"


def test_invalid_names_and_projects_are_refused(
    setup: tuple[PluginManager, FakeClaude, str], tmp_path: Path
) -> None:
    manager, fake, project = setup
    with pytest.raises(PluginError):
        manager.install("--scope=user@x", project, everywhere=False)
    with pytest.raises(PluginError):
        manager.install("a@b", str(tmp_path / "absent"), everywhere=False)
    with pytest.raises(PluginError):
        manager.add_marketplace("--malin")
    with pytest.raises(PluginError):
        manager.remove_marketplace("claude-plugins-official")
    assert fake.calls == []


def test_failures_are_explained_in_french(
    setup: tuple[PluginManager, FakeClaude, str],
) -> None:
    manager, fake, project = setup
    fake.fail_with["install"] = CommandResult(
        1,
        json.dumps(
            {
                "outcome": "failed",
                "failureCode": "not_found",
                "message": "Plugin not found",
            }
        ),
        "",
    )
    with pytest.raises(PluginError, match="Actualiser le catalogue"):
        manager.install("a@b", project, everywhere=False)
    fake.fail_with["install"] = CommandResult(
        1,
        "",
        "A marketplace-declared command must be confirmed: pass -y when not interactive",
    )
    with pytest.raises(PluginError, match="lançant un programme"):
        manager.install("a@b", project, everywhere=False)


def test_installed_view_per_project(
    setup: tuple[PluginManager, FakeClaude, str], tmp_path: Path
) -> None:
    manager, fake, project = setup
    fake.installed = [
        {"id": "local@m", "scope": "local", "enabled": True, "projectPath": project},
        {
            "id": "ailleurs@m",
            "scope": "local",
            "enabled": False,
            "projectPath": str(tmp_path / "autre"),
        },
        {"id": "partout@m", "scope": "user", "enabled": False},
        {"id": "double@m", "scope": "user", "enabled": True},
        {"id": "double@m", "scope": "local", "enabled": True, "projectPath": project},
        {"id": "cc-plugin-privacy@builtin", "scope": "user", "enabled": True},
    ]
    views = {text(v["id"]): v for v in manager.installed(project)}
    assert views["local@m"]["ici"] is True and views["local@m"]["portee"] == "local"
    assert (
        views["ailleurs@m"]["ici"] is False
        and views["ailleurs@m"]["autres_projets"] == 1
    )
    assert (
        views["partout@m"]["actif"] is False and views["partout@m"]["portee"] == "user"
    )
    # Désinstaller depuis ce projet retire d'abord l'installation propre au projet.
    assert views["double@m"]["portee"] == "local"
    assert views["cc-plugin-privacy@builtin"]["gere"] is True
    assert list(views)[-1] == "cc-plugin-privacy@builtin"


def test_toggle_and_uninstall(setup: tuple[PluginManager, FakeClaude, str]) -> None:
    manager, fake, project = setup
    fake.installed = [
        {"id": "partout@m", "scope": "user", "enabled": True},
        {"id": "cc-plugin-privacy@builtin", "scope": "user", "enabled": True},
    ]
    assert "coupé" in manager.set_enabled("partout@m", project, enabled=False)
    assert ["disable", "partout@m", "-s", "local", "--json"] in fake.commands()
    assert "tous tes projets" in manager.uninstall("partout@m", project)
    assert ["uninstall", "partout@m", "-s", "user", "--json"] in fake.commands()
    with pytest.raises(PluginError, match="application Claude"):
        manager.set_enabled("cc-plugin-privacy@builtin", project, enabled=False)
    with pytest.raises(PluginError, match="pas installé"):
        manager.uninstall("absent@m", project)


def test_details_are_parsed(setup: tuple[PluginManager, FakeClaude, str]) -> None:
    manager, _, project = setup
    details = manager.details("watch@claude-video", project)
    assert details["competences"] == 1
    assert details["automatismes"] == 1
    assert details["jetons_permanents"] == 1200
    assert details["lance_du_code"] is True


def test_marketplaces(setup: tuple[PluginManager, FakeClaude, str]) -> None:
    manager, fake, _ = setup
    listed = {text(m["nom"]): m for m in manager.marketplaces()}
    assert listed["anthropic-plugin-directory"]["retirable"] is False
    assert listed["claude-plugins-official"]["retirable"] is False
    assert listed["claude-video"]["retirable"] is True
    assert "communaute" in manager.add_marketplace("quelqu-un/plugins-claude")
    assert [
        "marketplace",
        "add",
        "quelqu-un/plugins-claude",
        "--json",
    ] in fake.commands()
    manager.remove_marketplace("claude-video")
    assert ["marketplace", "remove", "claude-video", "--json"] in fake.commands()


def test_routes_only_accept_known_projects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from fastapi.testclient import TestClient

    from free_claude_code.plus import web
    from free_claude_code.plus.app.events import EventBus
    from free_claude_code.plus.app.sessions import SessionManager
    from free_claude_code.plus.assistant.service import AssistantService
    from free_claude_code.plus.installation import (
        InstallationState,
        load_state,
        save_state,
    )
    from free_claude_code.plus.keychain import MemoryStore
    from free_claude_code.plus.supervisor import Supervisor
    from tests.plus.phase3.test_sessions import FakeClient, _no_env

    project = tmp_path / "projet"
    project.mkdir()
    stranger = tmp_path / "inconnu"
    stranger.mkdir()
    save_state(
        InstallationState(dossier_projet=str(project), etapes={"test_final": "valide"})
    )
    fake = FakeClaude(str(project))
    store = MemoryStore()
    supervisor = Supervisor(store, load_state)
    bus = EventBus()
    app = web.create_app(
        AssistantService(store, supervisor),
        supervisor,
        store,
        manager=SessionManager(bus, _no_env, client_factory=FakeClient),
        bus=bus,
        plugins=PluginManager(tmp_path / "plugins.json", runner=fake),
    )
    client = TestClient(
        app, base_url="http://127.0.0.1:8090", client=("127.0.0.1", 50000)
    )
    action = {"X-FCCPlus": "1"}
    found = obj(
        load_json_value(
            client.get("/api/app/plugins/catalogue", params={"q": "python"}).content
        )
    )
    assert _ids(found) == ["pyright-lsp@claude-plugins-official"]
    # Sans l'en-tête d'action : refusé.
    body = {"id": "pyright-lsp@claude-plugins-official", "projet": str(project)}
    assert client.post("/api/app/plugins/installer", json=body).status_code == 403
    ok = client.post("/api/app/plugins/installer", json=body, headers=action)
    assert obj(load_json_value(ok.content)).get("ok") is True
    # Un dossier qui n'est pas dans la barre de gauche : refusé.
    refused = client.post(
        "/api/app/plugins/installer",
        json={**body, "projet": str(stranger)},
        headers=action,
    )
    assert refused.status_code == 409
    assert all(cwd != str(stranger) for _, cwd in fake.calls)
