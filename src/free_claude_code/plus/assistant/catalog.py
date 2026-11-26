"""Contrôle hebdomadaire du catalogue NVIDIA et export de la configuration.

Le catalogue des modèles NVIDIA change souvent. Une fois par semaine, FCC+
vérifie que chaque modèle NVIDIA de ``fccplus.toml`` y figure encore et, pour
chaque modèle retiré, propose un remplacement (sans rien changer tout seul).
"""

import json
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

import httpx

from ..config import PlusConfig, plus_config_path
from ..installation import InstallationState
from ..json_access import arr, field, response_json, text
from ..keychain import SecretStore
from .profiles import DEFAULT_ROLES

WEEK_SECONDS = 7 * 24 * 3600
NVIDIA_PREFIX = "nvidia_nim/"
CATALOG_URL = "https://integrate.api.nvidia.com/v1/models"

type CatalogFetcher = Callable[[], set[str]]


def fetch_catalog(key: str | None = None) -> set[str]:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    data = response_json(httpx.get(CATALOG_URL, headers=headers, timeout=30))
    return {text(field(item, "id")) for item in arr(field(data, "data"))} - {""}


def catalog_alerts(config: PlusConfig, catalog: set[str]) -> list[str]:
    alerts: list[str] = []
    for role, models in config.roles.items():
        for model in models:
            if not model.startswith(NVIDIA_PREFIX):
                continue
            if model.removeprefix(NVIDIA_PREFIX) in catalog:
                continue
            replacement = _replacement(role, models, catalog)
            alerts.append(
                f"Le modèle {model.removeprefix(NVIDIA_PREFIX)} (rôle « {role} ») n'est "
                "plus au catalogue NVIDIA. "
                + (
                    f"Remplacement proposé : {replacement.removeprefix(NVIDIA_PREFIX)}."
                    if replacement
                    else "Aucun remplacement évident : choisis-en un dans Réglages."
                )
            )
    return alerts


def _replacement(role: str, current: Iterable[str], catalog: set[str]) -> str | None:
    used = set(current)
    candidates = DEFAULT_ROLES.get(role, []) + [
        m for ms in DEFAULT_ROLES.values() for m in ms
    ]
    return next(
        (
            model
            for model in candidates
            if model.startswith(NVIDIA_PREFIX)
            and model not in used
            and model.removeprefix(NVIDIA_PREFIX) in catalog
        ),
        None,
    )


def weekly_check(
    state: InstallationState,
    config: PlusConfig | None,
    fetch: CatalogFetcher,
    *,
    now: float | None = None,
) -> bool:
    """Contrôle si une semaine s'est écoulée. Vrai si l'état a changé."""
    now = time.time() if now is None else now
    if config is None or now - state.dernier_controle_catalogue < WEEK_SECONDS:
        return False
    try:
        catalog = fetch()
    except httpx.HTTPError, ValueError, KeyError:
        return False
    state.alertes_catalogue = catalog_alerts(config, catalog)
    state.dernier_controle_catalogue = now
    return True


def export_configuration(
    state: InstallationState, store: SecretStore, key_names: Iterable[str]
) -> str:
    """Toute la configuration FCC+ en un fichier JSON — sans aucune clé secrète."""
    path = plus_config_path()
    payload = {
        "format": "fccplus-export-1",
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "fccplus_toml": path.read_text(encoding="utf-8") if path.exists() else "",
        "installation": {
            "profil": state.profil,
            "dossier_projet": state.dossier_projet,
            "freellmapi_mode": state.freellmapi_mode,
            "freellmapi_url": state.freellmapi_url,
            "etapes": state.etapes,
        },
        "cles_enregistrees_dans_le_trousseau": sorted(
            name for name in key_names if store.get(name)
        ),
        "note": "Les clés ne sont jamais exportées : elles restent dans le Trousseau macOS.",
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
