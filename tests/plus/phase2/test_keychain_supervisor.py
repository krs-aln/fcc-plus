"""Trousseau macOS et environnement donné à FCC / FreeLLMAPI par le superviseur."""

import subprocess

import pytest

from free_claude_code.core.json_types import load_json_value
from free_claude_code.plus.installation import (
    InstallationState,
    load_state,
    save_state,
    state_path,
)
from free_claude_code.plus.json_access import field
from free_claude_code.plus.keychain import (
    FREELLMAPI_KEY,
    GROQ_KEY,
    NVIDIA_KEY,
    KeychainError,
    MacKeychain,
    MemoryStore,
)
from free_claude_code.plus.supervisor import fcc_environment, freellmapi_environment


class FakeSecurity:
    """Imite la commande ``security`` ; enregistre ce qui lui est passé."""

    def __init__(self) -> None:
        self.items: dict[str, str] = {}
        self.calls: list[list[str]] = []
        self.inputs: list[str] = []

    def __call__(
        self, args: list[str], *, input: str | None = None, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        if args[1] == "-i":
            assert input is not None
            self.inputs.append(input)
            account = input.split('-a "')[1].split('"')[0]
            raw = input.split(' -w "')[1].rsplit('"', 1)[0]
            self.items[account] = raw.replace('\\"', '"').replace("\\\\", "\\")
            return subprocess.CompletedProcess(args, 0, "", "")
        account = args[args.index("-a") + 1]
        if args[1] == "find-generic-password":
            if account in self.items:
                return subprocess.CompletedProcess(
                    args, 0, self.items[account] + "\n", ""
                )
            return subprocess.CompletedProcess(args, 44, "", "not found")
        self.items.pop(account, None)
        return subprocess.CompletedProcess(args, 0, "", "")


def test_key_never_appears_on_the_command_line() -> None:
    fake = FakeSecurity()
    keychain = MacKeychain(run=fake)
    keychain.set(NVIDIA_KEY, 'nvapi-SECRET"avec\\bizarre')
    assert keychain.get(NVIDIA_KEY) == 'nvapi-SECRET"avec\\bizarre'
    assert all("nvapi-SECRET" not in " ".join(call) for call in fake.calls)
    assert "nvapi-SECRET" in fake.inputs[0]
    keychain.delete(NVIDIA_KEY)
    assert keychain.get(NVIDIA_KEY) is None


def test_empty_or_multiline_keys_are_refused() -> None:
    keychain = MacKeychain(run=FakeSecurity())
    with pytest.raises(KeychainError):
        keychain.set(NVIDIA_KEY, "   ")
    with pytest.raises(KeychainError):
        keychain.set(NVIDIA_KEY, "ligne1\nligne2")


def test_fcc_environment_injects_keys_and_freellmapi_unified_key() -> None:
    store = MemoryStore(
        {NVIDIA_KEY: "nvapi-x", GROQ_KEY: "gsk_y", FREELLMAPI_KEY: "freellmapi-z"}
    )
    providers: list[dict[str, object]] = [
        {
            "provider_id": "custom_" + "a" * 32,
            "display_name": "freeLLMAPI",
            "api_keys": ["old"],
        },
        {"provider_id": "custom_" + "b" * 32, "display_name": "Autre"},
    ]
    env = fcc_environment(store, {"PATH": "/bin", "PORT": "8090"}, providers)
    assert env["PORT"] == "8082"  # un PORT hérité ne déplace pas FCC
    assert env["PATH"] == "/bin"
    assert env["NVIDIA_NIM_API_KEY"] == "nvapi-x"
    assert env["GROQ_API_KEY"] == "gsk_y"
    custom = load_json_value(env["FCC_CUSTOM_PROVIDERS"])
    assert field(custom, 0, "api_keys") == ["freellmapi-z"]
    assert field(custom, 1, "api_keys") is None
    assert providers[0]["api_keys"] == ["old"]


def test_freellmapi_receives_provider_keys_declaratively() -> None:
    store = MemoryStore({NVIDIA_KEY: "nvapi-x"})
    env = freellmapi_environment(store, {"NODE_ENV": "development"}, port=3001)
    assert env["HOST"] == "127.0.0.1" and env["PORT"] == "3001"
    assert "NODE_ENV" not in env
    config = load_json_value(env["FREEAPI_CONFIG_JSON"])
    assert config == {
        "keys": [{"platform": "nvidia", "key": "nvapi-x", "label": "fccplus"}]
    }


def test_installation_state_roundtrip_has_no_secrets() -> None:
    assert load_state() == InstallationState()
    state = InstallationState(
        etapes={"mac": "valide", "groq": "passe"}, profil="econome"
    )
    save_state(state)
    assert load_state() == state
    assert "nvapi" not in state_path().read_text()
    state_path().write_text('{"etapes": {"mac": "nimporte"}, "freellmapi_mode": "x"}')
    loaded = load_state()
    assert loaded.etapes == {} and loaded.freellmapi_mode == "aucun"
