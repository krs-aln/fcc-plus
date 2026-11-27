"""Réglages de l'interface FCC+ : fournisseurs, modèles par rôle, agents, anti-secrets.

Les changements sont écrits dans ``~/.fcc/fccplus.toml`` en gardant les
commentaires ; FCC+ relit ce fichier tout seul, sans redémarrage.
"""

from pathlib import Path

import tomlkit
from tomlkit.items import Table

from free_claude_code.core.json_types import JsonObject

from ..assistant.profiles import PROFILES, apply_profile
from ..config import PlusConfig, load_plus_config, plus_config_path
from ..installation import InstallationState
from ..keychain import GEMINI_KEY, GROQ_KEY, NVIDIA_KEY, OTHER_KEYS, SecretStore
from ..routing_log import RouteRecord

ROLE_INFO = {
    "vision": ("Vision", "quand la conversation contient une image"),
    "raisonnement": ("Raisonnement", "planification, architecture, niveau opus"),
    "code": ("Code", "écriture et modification du code"),
    "rapide": ("Rapide", "recherche de fichiers, petites tâches, niveau haiku"),
}
KNOWN_MODELS = {
    "nvidia/nemotron-3-ultra-550b-a55b": "Nemotron 3 Ultra",
    "nvidia/nemotron-3.5-lightning-30b-a3b": "Nemotron 3.5 Lightning",
    "nvidia/nemotron-3.5-super-vl-120b-a12b": "Nemotron 3.5 Super VL",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning": "Nemotron 3 Nano Omni",
    "mistralai/mistral-large-4-1t-a52b": "Mistral Large 4",
    "minimaxai/minimax-m3.1-flash": "MiniMax M3.1 Flash",
    "auto": "FreeLLMAPI (auto)",
}
OTHER_LABELS = {
    "OPENROUTER_API_KEY": ("openrouter", "OpenRouter"),
    "MISTRAL_API_KEY": ("mistral", "Mistral"),
    "CEREBRAS_API_KEY": ("cerebras", "Cerebras"),
    "COHERE_API_KEY": ("cohere", "Cohere"),
}


def model_label(ref: str) -> str:
    _provider, _sep, model = ref.partition("/")
    return KNOWN_MODELS.get(model, model.rsplit("/", 1)[-1] or ref)


def providers_status(store: SecretStore, state: InstallationState) -> list[JsonObject]:
    def key_line(provider_id: str, name: str, secret: str, usage: str) -> JsonObject:
        present = bool(store.get(secret))
        return {
            "id": provider_id,
            "nom": name,
            "ok": present,
            "detail": (
                f"Clé enregistrée · Trousseau · {usage}"
                if present
                else f"Non configuré · {usage}"
            ),
            "action": "Tester" if present else "Ajouter une clé",
        }

    lines = [key_line("nvidia", "NVIDIA", NVIDIA_KEY, "texte, code et vision")]
    if state.freellmapi_mode == "app":
        detail = "Ton app (port 31415) · relais vers de nombreuses offres gratuites"
    elif state.freellmapi_mode == "service":
        detail = "Service léger FCC+ (port 3001) · relais vers les offres gratuites"
    else:
        detail = "Non configuré"
    lines.append(
        {
            "id": "freellmapi",
            "nom": "FreeLLMAPI",
            "ok": state.freellmapi_mode != "aucun",
            "detail": detail,
            "action": "Tester",
        }
    )
    lines.append(key_line("groq", "Groq", GROQ_KEY, "transcription des vidéos"))
    lines.append(key_line("gemini", "Gemini", GEMINI_KEY, "analyse vidéo et secours"))
    for secret in OTHER_KEYS:
        provider_id, name = OTHER_LABELS[secret]
        lines.append(key_line(provider_id, name, secret, "facultatif"))
    return lines


def roles_view(config: PlusConfig | None) -> list[JsonObject]:
    roles = config.roles if config else {}
    return [
        {
            "id": role,
            "nom": ROLE_INFO.get(role, (role.capitalize(), ""))[0],
            "quand": ROLE_INFO.get(role, ("", ""))[1],
            "modeles": [{"ref": ref, "label": model_label(ref)} for ref in models],
        }
        for role, models in roles.items()
    ]


def model_choices(config: PlusConfig | None) -> list[JsonObject]:
    """Choix de la puce « Modèle » : Auto (routage FCC+), puis chaque modèle des rôles."""
    seen: dict[str, str] = {}
    for models in (config.roles if config else {}).values():
        for ref in models:
            if ref.startswith("nvidia_nim/"):
                seen.setdefault(ref, model_label(ref))
    return [{"id": "", "label": "Auto"}] + [
        {"id": ref, "label": label} for ref, label in seen.items()
    ]


def quota(
    records: list[RouteRecord], rate_limit: int, rate_window: float
) -> JsonObject:
    per_minute = max(1, round(rate_limit * 60 / rate_window)) if rate_window > 0 else 0
    return {"requetes": len(records), "max": per_minute}


def _document(path: Path) -> tomlkit.TOMLDocument:
    if not path.exists():
        apply_profile("equilibre", path)
    return tomlkit.parse(path.read_text(encoding="utf-8"))


def _write(path: Path, document: tomlkit.TOMLDocument) -> None:
    text = tomlkit.dumps(document)
    PlusConfig.model_validate(tomlkit.parse(text).unwrap())
    temporary = path.with_suffix(".toml.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _table(document: tomlkit.TOMLDocument, name: str) -> Table:
    existing = document.get(name)
    if isinstance(existing, Table):
        return existing
    table = tomlkit.table()
    document[name] = table
    return table


def set_role_models(role: str, models: list[str], path: Path | None = None) -> None:
    clean = [m.strip() for m in models if m.strip()]
    if not clean:
        raise ValueError("Un rôle doit garder au moins un modèle.")
    if any("/" not in m for m in clean):
        raise ValueError("Un modèle s'écrit « fournisseur/modèle ».")
    path = path or plus_config_path()
    document = _document(path)
    _table(document, "roles")[role] = clean
    _write(path, document)


def set_secrets_mode(mode: str, path: Path | None = None) -> None:
    if mode not in ("masquer", "bloquer"):
        raise ValueError("Mode inconnu : choisis « masquer » ou « bloquer ».")
    path = path or plus_config_path()
    document = _document(path)
    _table(document, "anti_secrets")["mode"] = mode
    _write(path, document)


def set_max_agents(count: int, path: Path | None = None) -> None:
    if not 1 <= count <= 6:
        raise ValueError("Entre 1 et 6 requêtes à la fois.")
    path = path or plus_config_path()
    document = _document(path)
    _table(document, "file_attente")["max_simultanees"] = count
    _write(path, document)


def settings_view(store: SecretStore, state: InstallationState) -> JsonObject:
    config = load_plus_config()
    return {
        "fournisseurs": providers_status(store, state),
        "roles": roles_view(config),
        "profil": state.profil or "equilibre",
        "profils": [
            {"id": p.id, "label": p.label, "description": p.description}
            for p in PROFILES.values()
        ],
        "anti_secrets": config.anti_secrets.mode if config else "masquer",
        "max_agents": config.file_attente.max_simultanees if config else 3,
    }
