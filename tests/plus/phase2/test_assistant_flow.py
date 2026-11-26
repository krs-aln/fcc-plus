"""Déroulé de l'assistant, réglages FCC et sécurité de la page."""

import json
import threading
from pathlib import Path
from typing import override

import pytest
from fastapi.testclient import TestClient

from free_claude_code.config.loader import ManagedConfigStore
from free_claude_code.core.json_types import load_json_value
from free_claude_code.plus import web
from free_claude_code.plus.assistant import fcc_config, providers
from free_claude_code.plus.assistant import service as service_module
from free_claude_code.plus.assistant.results import CheckResult
from free_claude_code.plus.assistant.service import AssistantError, AssistantService
from free_claude_code.plus.installation import load_state
from free_claude_code.plus.json_access import field
from free_claude_code.plus.keychain import (
    FREELLMAPI_KEY,
    GROQ_KEY,
    NVIDIA_KEY,
    MemoryStore,
)
from free_claude_code.plus.supervisor import Supervisor


def _managed(**values: str) -> None:
    store = ManagedConfigStore()
    store.initialize()
    snapshot = store.read()
    store.commit({**snapshot.managed, **values}, expected=snapshot)


def _ok() -> CheckResult:
    return CheckResult(True, "ok")


def _false() -> bool:
    return False


def test_existing_fcc_key_is_migrated_then_removed_from_env_file() -> None:
    _managed(NVIDIA_NIM_API_KEY='["nvapi-ancienne"]')
    assert fcc_config.existing_key("NVIDIA_NIM_API_KEY") == "nvapi-ancienne"
    fcc_config.remove_keys(("NVIDIA_NIM_API_KEY",))
    assert fcc_config.existing_key("NVIDIA_NIM_API_KEY") is None


def test_freellmapi_provider_is_declared_without_its_key() -> None:
    existing = [
        {
            "provider_id": "custom_" + "a" * 32,
            "display_name": "freeLLMAPI",
            "base_url": "http://127.0.0.1:31415/v1",
            "api_keys": ["freellmapi-ancienne"],
            "model_ids": ["auto"],
        }
    ]
    _managed(FCC_CUSTOM_PROVIDERS=json.dumps(existing))
    assert fcc_config.existing_freellmapi_key() == "freellmapi-ancienne"
    provider_id = fcc_config.upsert_freellmapi_provider("http://127.0.0.1:3001/v1/")
    assert provider_id == "custom_" + "a" * 32
    saved = load_json_value(fcc_config.managed_values()["FCC_CUSTOM_PROVIDERS"])
    assert field(saved, 0, "base_url") == "http://127.0.0.1:3001/v1"
    assert field(saved, 0, "api_keys") is None
    assert fcc_config.existing_freellmapi_key() is None


class FakeSupervisor(Supervisor):
    def __init__(self) -> None:
        super().__init__(MemoryStore(), load_state)
        self.restarts = 0

    @override
    def restart_fcc(self) -> bool:
        self.restarts += 1
        return True


@pytest.fixture
def assistant() -> AssistantService:
    return AssistantService(MemoryStore(), FakeSupervisor())


def test_steps_resume_at_first_unvalidated(
    assistant: AssistantService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_module, "check_mac", _ok)
    monkeypatch.setattr(service_module.freellmapi, "app_installed", _false)
    monkeypatch.setattr(service_module.freellmapi, "app_running", _false)
    assert assistant.overview()["current"] == "mac"
    assert assistant.verify("mac", {}).ok
    assert assistant.overview()["current"] == "outils"
    assert load_state().etapes["mac"] == "valide"


def test_mandatory_step_cannot_be_skipped_optional_can(
    assistant: AssistantService,
) -> None:
    with pytest.raises(AssistantError):
        assistant.skip("nvidia")
    warning = assistant.skip("groq")
    assert "transcrites" in warning
    assert load_state().etapes["groq"] == "passe"


def test_nvidia_key_goes_to_keychain_only_after_successful_test(
    assistant: AssistantService, monkeypatch: pytest.MonkeyPatch
) -> None:
    def check(key: str) -> CheckResult:
        return CheckResult(key == "nvapi-bonne", "x")

    monkeypatch.setattr(providers, "check_nvidia", check)
    assert not assistant.verify("nvidia", {"cle": "nvapi-mauvaise"}).ok
    assert assistant._store.get(NVIDIA_KEY) is None
    assert assistant.verify("nvidia", {"cle": "nvapi-bonne"}).ok
    assert assistant._store.get(NVIDIA_KEY) == "nvapi-bonne"


def test_legacy_key_is_reused_and_moved(
    assistant: AssistantService, monkeypatch: pytest.MonkeyPatch
) -> None:
    _managed(GROQ_API_KEY="gsk_ancienne")

    def check(provider: providers.KeyProvider, key: str) -> CheckResult:
        del provider
        return CheckResult(key == "gsk_ancienne", "ok")

    monkeypatch.setattr(providers, "check_key", check)
    assert assistant.verify("groq", {"utiliser_existante": True}).ok
    assert assistant._store.get(GROQ_KEY) == "gsk_ancienne"
    assert fcc_config.existing_key("GROQ_API_KEY") is None


def test_freellmapi_app_mode(
    assistant: AssistantService, monkeypatch: pytest.MonkeyPatch
) -> None:
    def check(url: str, key: str) -> CheckResult:
        del url, key
        return CheckResult(True, "FreeLLMAPI répond.")

    monkeypatch.setattr(service_module.freellmapi, "check_endpoint", check)
    result = assistant.verify("freellmapi", {"mode": "app", "cle": "freellmapi-k"})
    assert result.ok
    assert assistant._store.get(FREELLMAPI_KEY) == "freellmapi-k"
    state = load_state()
    assert state.freellmapi_mode == "app" and state.freellmapi_url.endswith(":31415/v1")
    saved = load_json_value(fcc_config.managed_values()["FCC_CUSTOM_PROVIDERS"])
    assert field(saved, 0, "display_name") == "FreeLLMAPI"
    assert field(saved, 0, "api_keys") is None


def test_profile_step_writes_config_and_folder(
    assistant: AssistantService, tmp_path: Path
) -> None:
    folder = tmp_path / "Projets"
    refused = assistant.verify("profil", {"profil": "qualite", "dossier": str(folder)})
    assert not refused.ok
    accepted = assistant.verify(
        "profil", {"profil": "qualite", "dossier": str(folder), "creer": True}
    )
    assert accepted.ok and folder.is_dir()
    state = load_state()
    assert state.profil == "qualite" and state.dossier_projet == str(folder)


def test_other_provider_key_is_optional(
    assistant: AssistantService, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not assistant.verify("autres", {}).ok

    def check(provider: providers.KeyProvider, key: str) -> CheckResult:
        del provider, key
        return CheckResult(True, "ok")

    monkeypatch.setattr(providers, "check_key", check)
    assert assistant.verify(
        "autres", {"fournisseur": "openrouter", "cle": "sk-or-x"}
    ).ok
    assert assistant._store.get("OPENROUTER_API_KEY") == "sk-or-x"
    with pytest.raises(AssistantError):
        assistant.verify("autres", {"fournisseur": "groq", "cle": "gsk_x"})


def test_web_actions_require_local_origin_and_header(
    assistant: AssistantService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_module, "check_mac", _ok)
    app = web.create_app(assistant, assistant._supervisor, MemoryStore())
    with TestClient(
        app, base_url="http://127.0.0.1:8090", client=("127.0.0.1", 50000)
    ) as client:
        assert client.get("/assistant").status_code == 200
        assert client.post("/api/etapes/mac/verifier", json={}).status_code == 403
        ok = client.post(
            "/api/etapes/mac/verifier", json={}, headers={"X-FCCPlus": "1"}
        )
        assert ok.status_code == 200 and field(load_json_value(ok.text), "ok") is True
        foreign = client.get("/api/etat", headers={"Host": "evil.example"})
        assert foreign.status_code == 403
        export = client.get("/api/export")
        assert export.status_code == 200 and "fccplus-export-1" in export.text


def test_remote_client_is_refused(assistant: AssistantService) -> None:
    app = web.create_app(assistant, assistant._supervisor, MemoryStore())
    with TestClient(
        app, base_url="http://127.0.0.1:8090", client=("192.168.1.20", 50000)
    ) as client:
        assert client.get("/assistant").status_code == 403


def test_same_tool_cannot_be_installed_twice_at_once(
    assistant: AssistantService, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = threading.Event()
    release = threading.Event()

    def slow_install(tool_id: str) -> str:
        started.set()
        release.wait(5)
        return f"{tool_id} installé"

    monkeypatch.setattr(service_module.tools, "install", slow_install)
    worker = threading.Thread(target=assistant.install_tool, args=("ffmpeg",))
    worker.start()
    assert started.wait(5)
    with pytest.raises(AssistantError, match="déjà en cours"):
        assistant.install_tool("ffmpeg")
    release.set()
    worker.join(5)
    assert assistant.install_tool("ffmpeg") == "ffmpeg installé"
