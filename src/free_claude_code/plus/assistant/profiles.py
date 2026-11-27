"""Étape 8 : profils (Équilibré / Économe / Qualité max) et dossier de projet.

Le profil choisi écrit ``~/.fcc/fccplus.toml`` (l'ancien fichier est gardé
en ``fccplus.toml.bak``). Les modèles par défaut sont ceux vérifiés lors des
tests réels ; le contrôle hebdomadaire du catalogue propose des remplacements.
"""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import tomlkit

from ..config import PlusConfig, plus_config_path
from .results import CheckLine, CheckResult

ULTRA = "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"
LIGHTNING = "nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b"
MISTRAL = "nvidia_nim/mistralai/mistral-large-4-1t-a52b"
# MiniMax M3.1 Flash, servi gratuitement par NVIDIA (vérifié le 26/11/2026).
MINIMAX = "nvidia_nim/minimaxai/minimax-m3.1-flash"
VISION = "nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b"
OMNI = "nvidia_nim/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
FREELLMAPI = "freellmapi/auto"

DEFAULT_ROLES: dict[str, list[str]] = {
    "vision": [VISION, OMNI],
    "raisonnement": [ULTRA, MINIMAX, MISTRAL, FREELLMAPI],
    "code": [ULTRA, MINIMAX, MISTRAL, FREELLMAPI],
    "rapide": [LIGHTNING, ULTRA, FREELLMAPI],
}
PLAN_WORDS = [
    "planifie",
    "plan d'action",
    "architecture",
    "conçois",
    "plan mode is active",
]


@dataclass(frozen=True, slots=True)
class Profile:
    id: str
    label: str
    description: str
    roles: dict[str, list[str]]
    rules: list[dict[str, object]]
    cache_minutes: int
    max_parallel: int
    compression_limit: int
    compression_roles: list[str]


PROFILES: dict[str, Profile] = {
    "equilibre": Profile(
        "equilibre",
        "Équilibré",
        "Le bon modèle pour chaque tâche, 3 requêtes en parallèle au plus.",
        DEFAULT_ROLES,
        [
            {"role": "raisonnement", "mots_cles": PLAN_WORDS},
            {"role": "rapide", "niveaux": ["haiku"]},
            {"role": "raisonnement", "niveaux": ["opus", "fable"]},
            {"role": "code", "niveaux": ["sonnet"]},
        ],
        60,
        3,
        30_000,
        ["rapide"],
    ),
    "econome": Profile(
        "econome",
        "Économe",
        "Préserve le quota gratuit : modèles rapides en priorité, 2 requêtes à la "
        "fois, cache plus long, résultats d'outils raccourcis partout.",
        {**DEFAULT_ROLES, "code": [LIGHTNING, MINIMAX, ULTRA, FREELLMAPI]},
        [
            {"role": "raisonnement", "mots_cles": PLAN_WORDS},
            {"role": "rapide", "niveaux": ["haiku", "sonnet"]},
            {"role": "raisonnement", "niveaux": ["opus", "fable"]},
        ],
        240,
        2,
        20_000,
        [],
    ),
    "qualite": Profile(
        "qualite",
        "Qualité max",
        "Le modèle le plus capable même pour les petites tâches ; plus lent et "
        "plus gourmand en quota.",
        {**DEFAULT_ROLES, "rapide": [ULTRA, LIGHTNING, FREELLMAPI]},
        [
            {"role": "raisonnement", "mots_cles": PLAN_WORDS},
            {"role": "raisonnement", "niveaux": ["opus", "fable", "sonnet"]},
            {"role": "rapide", "niveaux": ["haiku"]},
        ],
        30,
        3,
        60_000,
        ["rapide"],
    ),
}


def render_profile(profile: Profile) -> str:
    document = tomlkit.document()
    document.add(tomlkit.comment(f"Réglages FCC+ — profil « {profile.label} »."))
    document.add(
        tomlkit.comment("Écrit par l'assistant d'installation ; modifiable à la main.")
    )
    document.add(
        tomlkit.comment("Explications de chaque réglage : fccplus.exemple.toml.")
    )
    document.add(tomlkit.nl())
    roles = tomlkit.table()
    for role, models in profile.roles.items():
        roles.add(role, models)
    document.add("roles", roles)
    rules = tomlkit.aot()
    for rule in profile.rules:
        rules.append(tomlkit.item(rule))
    document.add("regles", rules)
    document.add(
        "anti_secrets", {"actif": True, "mode": "masquer", "motifs_supplementaires": []}
    )
    document.add(
        "compression",
        {
            "actif": True,
            "seuil_caracteres": profile.compression_limit,
            "roles": profile.compression_roles,
        },
    )
    document.add(
        "cache",
        {"actif": True, "duree_minutes": profile.cache_minutes, "taille_max_mo": 1024},
    )
    document.add(
        "file_attente",
        {
            "actif": True,
            "max_simultanees": profile.max_parallel,
            "priorites": {"principal": 0, "utilitaire": 1, "sous-agent": 2},
        },
    )
    text = tomlkit.dumps(document)
    PlusConfig.model_validate(tomlkit.parse(text).unwrap())
    return text


def apply_profile(profile_id: str, path: Path | None = None) -> Path:
    profile = PROFILES[profile_id]
    path = path or plus_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_suffix(".toml.bak"))
    path.write_text(render_profile(profile), encoding="utf-8")
    return path


def default_project_dir() -> Path:
    return Path.home() / "Projets"


def check_project_dir(raw: str, *, create: bool = False) -> CheckResult:
    text = raw.strip()
    if not text:
        return CheckResult(False, "Indique un dossier de projet.")
    path = Path(os.path.expanduser(text))
    if not path.is_absolute():
        return CheckResult(False, "Indique un chemin complet, par exemple ~/Projets.")
    if not path.exists() and create:
        path.mkdir(parents=True, exist_ok=True)
    if not path.is_dir():
        return CheckResult(
            False,
            f"Le dossier {path} n'existe pas.",
            (
                CheckLine(
                    "Dossier",
                    False,
                    str(path),
                    action="creer_dossier",
                    action_label="Le créer",
                ),
            ),
        )
    if not os.access(path, os.R_OK | os.W_OK):
        return CheckResult(
            False, f"Le dossier {path} n'est pas accessible en écriture."
        )
    return CheckResult(
        True, f"Dossier accessible : {path}", (CheckLine("Dossier", True, str(path)),)
    )
