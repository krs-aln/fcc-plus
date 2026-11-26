"""Lecture et mise à jour des réglages de FCC (``~/.fcc/.env``) par l'assistant.

L'assistant ne garde dans ce fichier que des réglages non secrets : les clés
vont dans le Trousseau, et le superviseur les redonne à FCC au démarrage.
"""

import json
import uuid

from free_claude_code.config.api_keys import normalize_api_keys
from free_claude_code.config.custom_providers import CUSTOM_PROVIDERS_ENV
from free_claude_code.config.loader import ManagedConfigStore
from free_claude_code.core.json_types import JsonValue, load_json_value

from ..json_access import arr, obj, text
from ..supervisor import FREELLMAPI_NAME

PROXY_TOKEN_ENV = "ANTHROPIC_AUTH_TOKEN"


def _store() -> ManagedConfigStore:
    store = ManagedConfigStore()
    store.initialize()
    return store


def managed_values() -> dict[str, str]:
    return dict(_store().read().managed)


def existing_key(env_name: str) -> str | None:
    """Clé déjà saisie dans FCC (avant FCC+), pour la proposer à la migration."""
    raw = managed_values().get(env_name, "").strip()
    if not raw:
        return None
    try:
        keys = normalize_api_keys(raw)
    except ValueError:
        return None
    return keys[0].get_secret_value() if keys else None


def proxy_token() -> str | None:
    raw = managed_values().get(PROXY_TOKEN_ENV, "").strip()
    return raw or None


def remove_keys(env_names: tuple[str, ...]) -> None:
    """Retire des clés de ``~/.fcc/.env`` (elles sont désormais dans le Trousseau)."""
    store = _store()
    snapshot = store.read()
    values = dict(snapshot.managed)
    if not any(name in values for name in env_names):
        return
    for name in env_names:
        values.pop(name, None)
    store.commit(values, expected=snapshot)


def upsert_freellmapi_provider(base_url: str) -> str:
    """Déclare FreeLLMAPI comme fournisseur personnalisé de FCC (sans sa clé).

    Renvoie l'identifiant du fournisseur. La clé unique est rangée dans le
    Trousseau et donnée à FCC par le superviseur.
    """
    store = _store()
    snapshot = store.read()
    values = dict(snapshot.managed)
    providers = _custom_providers(values)
    entry = next(
        (
            item
            for item in providers
            if text(item.get("display_name")).casefold() == FREELLMAPI_NAME
        ),
        None,
    )
    if entry is None:
        created: dict[str, JsonValue] = {
            "provider_id": f"custom_{uuid.uuid4().hex}",
            "display_name": "FreeLLMAPI",
        }
        providers.append(created)
        entry = created
    entry["base_url"] = base_url.rstrip("/")
    entry["api_format"] = "openai_chat"
    entry["reasoning_format"] = "provider_default"
    entry["reasoning_history_format"] = "reasoning_content"
    entry["model_ids"] = ["auto"]
    entry.pop("api_keys", None)
    entry.pop("api_key", None)
    values[CUSTOM_PROVIDERS_ENV] = json.dumps(
        providers, ensure_ascii=False, separators=(",", ":")
    )
    store.commit(values, expected=snapshot)
    return str(entry["provider_id"])


def existing_freellmapi_key() -> str | None:
    """Clé unique FreeLLMAPI déjà saisie dans FCC Admin (avant FCC+)."""
    for item in _custom_providers(managed_values()):
        if text(item.get("display_name")).casefold() != FREELLMAPI_NAME:
            continue
        try:
            keys = normalize_api_keys(item.get("api_keys") or item.get("api_key"))
        except ValueError:
            return None
        return keys[0].get_secret_value() if keys else None
    return None


def _custom_providers(values: dict[str, str]) -> list[dict[str, JsonValue]]:
    raw = values.get(CUSTOM_PROVIDERS_ENV, "").strip()
    try:
        data = load_json_value(raw) if raw else None
    except ValueError:
        return []
    return [obj(item) for item in arr(data) if isinstance(item, dict)]
