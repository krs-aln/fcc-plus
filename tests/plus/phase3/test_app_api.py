"""Réglages et routes de l'application FCC+ (avec un faux client Claude Code)."""

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from free_claude_code.core.json_types import load_json_value
from free_claude_code.plus import web
from free_claude_code.plus.app import api
from free_claude_code.plus.app import settings as app_settings
from free_claude_code.plus.app.events import EventBus
from free_claude_code.plus.app.sessions import SessionManager
from free_claude_code.plus.assistant.service import AssistantService
from free_claude_code.plus.config import PlusConfig, load_plus_config
from free_claude_code.plus.installation import InstallationState, load_state, save_state
from free_claude_code.plus.json_access import arr, field, obj
from free_claude_code.plus.keychain import NVIDIA_KEY, MemoryStore
from free_claude_code.plus.routing_log import RouteRecord
from free_claude_code.plus.supervisor import ManagedProcess, Supervisor
from tests.plus.phase3.test_sessions import SCRIPT, FakeClient, _no_env, _reset

LOCAL = "http://127.0.0.1:8090"
ACTION = {"X-FCCPlus": "1"}


def test_model_labels_and_choices() -> None:
    assert (
        app_settings.model_label("nvidia_nim/minimaxai/minimax-m3.1-flash")
        == "MiniMax M3.1 Flash"
    )
    assert app_settings.model_label("nvidia_nim/vendor/inconnu-7b") == "inconnu-7b"
    config = PlusConfig(
        roles={
            "code": ("nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b", "freellmapi/auto")
        }
    )
    choices = app_settings.model_choices(config)
    assert choices[0] == {"id": "", "label": "Auto"}
    assert [c["label"] for c in choices[1:]] == ["Nemotron 3 Ultra"]


def test_quota_per_minute() -> None:
    records = [RouteRecord(0, "principal", "code", "m", 0)] * 5
    assert app_settings.quota(records, rate_limit=40, rate_window=60) == {
        "requetes": 5,
        "max": 40,
    }
    assert app_settings.quota([], rate_limit=1, rate_window=2) == {
        "requetes": 0,
        "max": 30,
    }


def test_settings_edits_keep_a_valid_config(tmp_path: Path) -> None:
    path = tmp_path / "fccplus.toml"
    app_settings.set_role_models("code", ["nvidia_nim/a/b", "freellmapi/auto"], path)
    app_settings.set_secrets_mode("bloquer", path)
    app_settings.set_max_agents(2, path)
    text = path.read_text()
    assert (
        "profil" in text
    )  # le fichier part du profil « Équilibré », commentaires gardés
    import tomllib

    config = PlusConfig.model_validate(tomllib.loads(text))
    assert config.roles["code"] == ("nvidia_nim/a/b", "freellmapi/auto")
    assert config.anti_secrets.mode == "bloquer"
    assert config.file_attente.max_simultanees == 2
    with pytest.raises(ValueError):
        app_settings.set_role_models("code", [], path)
    with pytest.raises(ValueError):
        app_settings.set_role_models("code", ["sans-fournisseur"], path)
    with pytest.raises(ValueError):
        app_settings.set_secrets_mode("peut-etre", path)
    with pytest.raises(ValueError):
        app_settings.set_max_agents(12, path)


def test_providers_status_reflects_keychain() -> None:
    store = MemoryStore({NVIDIA_KEY: "nvapi-x"})
    lines = app_settings.providers_status(
        store, InstallationState(freellmapi_mode="app")
    )
    by_id = {str(line["id"]): line for line in lines}
    assert by_id["nvidia"]["ok"] is True and by_id["nvidia"]["action"] == "Tester"
    assert by_id["groq"]["ok"] is False and by_id["groq"]["action"] == "Ajouter une clé"
    assert "31415" in str(by_id["freellmapi"]["detail"])


def test_attachments_split_images_and_files(tmp_path: Path) -> None:
    png = base64.b64encode(b"\x89PNG").decode()
    txt = base64.b64encode(b"bonjour").decode()
    items = api.attachments_from(
        str(tmp_path),
        [
            {"nom": "capture.png", "type": "image/png", "donnees_b64": png},
            {"nom": "../../notes.txt", "type": "text/plain", "donnees_b64": txt},
            {"nom": "notes.txt", "type": "text/plain", "donnees_b64": txt},
        ],
    )
    assert items[0].data_b64 == png and not items[0].path
    assert items[1].path == str(tmp_path / ".fccplus" / "pieces" / "notes.txt")
    assert items[2].path.endswith("notes-1.txt")
    assert Path(items[1].path).read_bytes() == b"bonjour"
    with pytest.raises(ValueError, match="illisible"):
        api.attachments_from(str(tmp_path), [{"nom": "x", "donnees_b64": "%%%"}])


def _healthy(self: ManagedProcess) -> bool:
    del self
    return True


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setattr(ManagedProcess, "healthy", _healthy)  # FCC « tourne déjà »
    save_state(
        InstallationState(dossier_projet=str(tmp_path), etapes={"test_final": "valide"})
    )
    store = MemoryStore()
    supervisor = Supervisor(store, load_state)
    bus = EventBus()
    manager = SessionManager(bus, _no_env, client_factory=FakeClient)
    app = web.create_app(
        AssistantService(store, supervisor), supervisor, store, manager=manager, bus=bus
    )
    return TestClient(app, base_url=LOCAL, client=("127.0.0.1", 50000))


def test_root_goes_to_app_once_installed(client: TestClient) -> None:
    with client:
        response = client.get("/", follow_redirects=False)
        assert response.headers["location"] == "/app"
        page = client.get("/app")
        assert page.status_code in (200, 503)


def test_overview_lists_projects_and_models(client: TestClient, tmp_path: Path) -> None:
    with client:
        data = load_json_value(client.get("/api/app/etat").text)
    assert field(data, "projets", 0, "chemin") == str(tmp_path)
    assert field(data, "modeles", 0, "label") == "Auto"
    assert field(data, "fcc_actif") is True


def test_add_project_validates_folder(client: TestClient, tmp_path: Path) -> None:
    other = tmp_path / "autre"
    other.mkdir()
    with client:
        assert (
            client.post("/api/app/projets", json={"chemin": str(other)}).status_code
            == 403
        )
        refused = client.post(
            "/api/app/projets", json={"chemin": "/nexiste/pas"}, headers=ACTION
        )
        assert refused.status_code == 400
        assert (
            client.post(
                "/api/app/projets", json={"chemin": str(other)}, headers=ACTION
            ).status_code
            == 200
        )
    assert load_state().projets == [str(other)]


def test_send_streams_events_over_websocket(client: TestClient, tmp_path: Path) -> None:
    _reset(SCRIPT, ask_permission=False)
    with (
        client,
        client.websocket_connect(
            "/api/app/flux", headers={"origin": LOCAL, "host": "127.0.0.1:8090"}
        ) as socket,
    ):
        hello = load_json_value(socket.receive_text())
        assert field(hello, "type") == "bonjour"
        sent = client.post(
            "/api/app/envoyer",
            json={"projet": str(tmp_path), "texte": "Salut"},
            headers=ACTION,
        )
        assert sent.status_code == 200
        kinds: list[str] = []
        while "fin" not in kinds:
            kinds.append(str(field(load_json_value(socket.receive_text()), "type")))
    assert "message" in kinds and "texte" in kinds


def test_websocket_from_another_site_is_refused(client: TestClient) -> None:
    with (
        client,
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            "/api/app/flux",
            headers={"origin": "https://evil.example", "host": "127.0.0.1:8090"},
        ) as socket,
    ):
        socket.receive_text()


def test_empty_message_and_unknown_decision_are_refused(
    client: TestClient, tmp_path: Path
) -> None:
    with client:
        empty = client.post(
            "/api/app/envoyer",
            json={"projet": str(tmp_path), "texte": "  "},
            headers=ACTION,
        )
        assert empty.status_code == 400 and "Écris" in empty.text
        odd = client.post(
            "/api/app/sessions/x/permissions/y",
            json={"decision": "peut-etre"},
            headers=ACTION,
        )
        assert odd.status_code == 400


def test_settings_routes(client: TestClient) -> None:
    with client:
        view = load_json_value(client.get("/api/app/reglages").text)
        assert [field(p, "id") for p in arr(field(view, "profils"))] == [
            "equilibre",
            "econome",
            "qualite",
        ]
        assert (
            client.post(
                "/api/app/reglages/profil", json={"profil": "econome"}, headers=ACTION
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/app/reglages/agents", json={"max": 2}, headers=ACTION
            ).status_code
            == 200
        )
        bad = client.post(
            "/api/app/reglages/roles/code", json={"modeles": []}, headers=ACTION
        )
        assert bad.status_code == 400
    config = load_plus_config()
    assert config is not None and config.file_attente.max_simultanees == 2
    assert load_state().profil == "econome"
    assert obj(view).get("anti_secrets") == "masquer"
