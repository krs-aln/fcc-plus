"""Filtre anti-secrets : un faux secret de test n'atteint jamais le fournisseur."""

import pytest
from pydantic import SecretStr

from free_claude_code.application.errors import InvalidRequestError
from free_claude_code.config.settings import Settings
from free_claude_code.core.json_types import JsonObject
from free_claude_code.plus.config import SecretsConfig
from free_claude_code.plus.secrets_filter import (
    SecretFilter,
    SecretScan,
    configured_secrets,
    filter_secrets,
)
from tests.plus.json_path import at

FAKE_SECRETS = {
    "cle_nvidia": "nvapi-TESTabcdefghijklmnopqrstuvwxyz0123456789",
    "cle_openai": "sk-proj-TESTabcdefghijklmnopqrstuv0123",
    "cle_anthropic": "sk-ant-api03-TESTabcdefghijklmnopqrstuvwx",
    "cle_groq": "gsk_TESTabcdefghijklmnopqrstuvwxyz",
    "cle_google": "AIzaSyTEST0123456789abcdefghijklmnopqrs",
    "jeton_github": "ghp_TESTabcdefghijklmnopqrstuvwxyz012345",
    "cle_aws": "AKIATESTABCDEFGHIJKL",
    "cle_huggingface": "hf_TESTabcdefghijklmnopqrstuvwxyz0123",
    "cle_freellmapi": "freellmapi-TESTabcdefghijkl0123",
    "jeton_jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.TESTsignature123",
}


def _mask(
    text: str, config: SecretsConfig | None = None, known: tuple[str, ...] = ()
) -> tuple[str, SecretScan]:
    scan = SecretScan()
    result = SecretFilter(config or SecretsConfig(), known).mask_text(text, scan)
    return result, scan


@pytest.mark.parametrize(("kind", "secret"), FAKE_SECRETS.items())
def test_known_formats_are_masked(kind: str, secret: str) -> None:
    masked, scan = _mask(f"voici la clé {secret} à utiliser")
    assert secret not in masked
    assert f"[SECRET MASQUÉ PAR FCC+ : {kind}]" in masked
    assert scan.found == {kind: 1}


def test_private_key_block_is_masked_entirely() -> None:
    key = (
        "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAE\n"
        "-----END OPENSSH PRIVATE KEY-----"
    )
    masked, _scan = _mask(f"cat ~/.ssh/id_ed25519\n{key}\n")
    assert "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAE" not in masked
    assert "cle_privee" in masked


def test_env_file_values_are_masked_but_names_kept() -> None:
    env = (
        "DATABASE_URL=postgres://app:Sup3rS3cret@db.local/app\n"
        "IBKR_PASSWORD=MonMotDePasse42\n"
        "export STRIPE_SECRET='abc123def456'\n"
        "API_KEY=\n"
        "DEBUG=true\n"
    )
    masked, scan = _mask(env)
    assert "Sup3rS3cret" not in masked
    assert "MonMotDePasse42" not in masked
    assert "abc123def456" not in masked
    assert "IBKR_PASSWORD=" in masked
    assert "DEBUG=true" in masked
    assert scan.found["valeur_sensible"] == 2
    assert scan.found["mot_de_passe_url"] == 1


@pytest.mark.parametrize(
    "line",
    [
        "     3\tIBKR_PASSWORD=MotDePasseBidon2026",
        "3→IBKR_PASSWORD=MotDePasseBidon2026",
        "  12→export IBKR_PASSWORD=MotDePasseBidon2026",
    ],
)
def test_env_lines_shown_by_claude_code_read_tool_are_masked(line: str) -> None:
    masked, scan = _mask(f"     1\tAPP_NAME=essai\n{line}\n")
    assert "MotDePasseBidon2026" not in masked
    assert "APP_NAME=essai" in masked
    assert scan.found == {"valeur_sensible": 1}


def test_quoted_config_values_are_masked() -> None:
    masked, _scan = _mask('config = {"api_key": "ma-cle-privee-1234", "port": "8080"}')
    assert "ma-cle-privee-1234" not in masked
    assert '"port": "8080"' in masked


def test_ordinary_code_is_left_untouched() -> None:
    code = (
        "token = get_token()\n"
        "password = os.environ['DB_PASSWORD']\n"
        'API_KEY = "<your-key-here>"\n'
        "def refresh_token(self): ...\n"
    )
    masked, scan = _mask(code)
    assert masked == code
    assert scan.total == 0


def test_user_patterns_and_configured_keys_are_masked() -> None:
    config = SecretsConfig(motifs_supplementaires=(r"\bU\d{7}\b",))
    masked, scan = _mask(
        "compte IBKR U1234567, clé maison abcdefgh12345678",
        config,
        known=("abcdefgh12345678",),
    )
    assert "U1234567" not in masked
    assert "abcdefgh12345678" not in masked
    assert scan.found == {"motif_personnel": 1, "cle_configuree": 1}


def test_configured_secrets_come_from_fcc_settings() -> None:
    settings = Settings(nvidia_nim_api_keys=(SecretStr("nvapi-configured-key-0001"),))
    assert "nvapi-configured-key-0001" in configured_secrets(settings)


def _conversation(secret: str) -> JsonObject:
    return {
        "model": "claude-sonnet-4-5",
        "system": [{"type": "text", "text": f"Projet. Jeton : {secret}"}],
        "messages": [
            {"role": "user", "content": f"Ma clé est {secret}"},
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Bash",
                        "input": {"command": f"curl -H 'Authorization: {secret}'"},
                    }
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_1",
                        "content": [
                            {"type": "text", "text": f"NVIDIA_API_KEY={secret}"}
                        ],
                    },
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": "nvapiAAAA",
                        },
                    },
                ],
            },
        ],
    }


def test_whole_conversation_is_filtered_except_technical_fields() -> None:
    secret = FAKE_SECRETS["cle_nvidia"]
    body = _conversation(secret)
    scan = filter_secrets(body, SecretsConfig(), Settings())
    assert secret not in str(body)
    assert scan.total == 4
    assert at(body, "messages", 2, "content", 1, "source", "data") == "nvapiAAAA"
    assert at(body, "messages", 1, "content", 0, "id") == "toolu_1"


def test_block_mode_refuses_with_a_french_message() -> None:
    body = _conversation(FAKE_SECRETS["cle_nvidia"])
    with pytest.raises(InvalidRequestError, match="FCC\\+ a bloqué l'envoi"):
        filter_secrets(body, SecretsConfig(mode="bloquer"), Settings())


def test_disabled_filter_changes_nothing() -> None:
    body = _conversation(FAKE_SECRETS["cle_nvidia"])
    before = str(body)
    assert filter_secrets(body, SecretsConfig(actif=False), Settings()).total == 0
    assert str(body) == before
