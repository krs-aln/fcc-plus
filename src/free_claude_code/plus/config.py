"""Lecture des réglages FCC+ depuis ``~/.fcc/fccplus.toml``.

Le fichier est relu automatiquement quand il change (pas besoin de redémarrer).
S'il est absent, FCC+ est entièrement désactivé.
"""

import threading
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from free_claude_code.config import paths

PLUS_CONFIG_FILENAME = "fccplus.toml"

type AgentKind = Literal["principal", "sous-agent", "utilitaire"]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TaskRule(_Strict):
    """Une règle de routage par tâche : toutes les conditions données doivent être vraies."""

    role: str = Field(min_length=1)
    # Niveau Claude Code demandé : "opus", "sonnet", "haiku", "fable".
    niveaux: tuple[str, ...] = ()
    # Mots présents dans la dernière consigne écrite par l'utilisateur.
    mots_cles: tuple[str, ...] = ()
    # La requête ne propose QUE ces outils (ex. un agent de recherche de fichiers).
    outils_seulement: tuple[str, ...] = ()
    # Type d'agent qui envoie la requête.
    agents: tuple[AgentKind, ...] = ()

    @field_validator("niveaux", "mots_cles", "outils_seulement")
    @classmethod
    def _lowercase(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(value.strip().lower() for value in values if value.strip())


class SecretsConfig(_Strict):
    actif: bool = True
    # "masquer" remplace le secret par un repère ; "bloquer" refuse l'envoi.
    mode: Literal["masquer", "bloquer"] = "masquer"
    # Expressions régulières supplémentaires à considérer comme secrètes.
    motifs_supplementaires: tuple[str, ...] = ()


class CompressionConfig(_Strict):
    actif: bool = True
    # Un résultat d'outil plus long que ce nombre de caractères est raccourci.
    seuil_caracteres: int = Field(default=30_000, ge=1_000)
    # Rôles concernés (vide = tous les rôles).
    roles: tuple[str, ...] = ("rapide",)


class CacheConfig(_Strict):
    actif: bool = True
    duree_minutes: int = Field(default=60, ge=1)
    taille_max_mo: int = Field(default=1024, ge=1)


class QueueConfig(_Strict):
    actif: bool = True
    # Nombre de requêtes envoyées en même temps aux fournisseurs.
    max_simultanees: int = Field(default=3, ge=1)
    # Plus le chiffre est petit, plus l'agent passe en premier.
    priorites: dict[str, int] = Field(
        default_factory=lambda: {"principal": 0, "utilitaire": 1, "sous-agent": 2}
    )


class PlusConfig(_Strict):
    """Réglages complets de FCC+."""

    # Rôle -> modèles par ordre de préférence ("fournisseur/modèle").
    # Le premier est utilisé ; les suivants servent de secours.
    roles: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    # Règles de routage par tâche, testées dans l'ordre.
    regles: tuple[TaskRule, ...] = ()
    anti_secrets: SecretsConfig = SecretsConfig()
    compression: CompressionConfig = CompressionConfig()
    cache: CacheConfig = CacheConfig()
    file_attente: QueueConfig = QueueConfig()


def plus_config_path() -> Path:
    return paths.config_dir_path() / PLUS_CONFIG_FILENAME


@dataclass(frozen=True, slots=True)
class _Cached:
    path: Path
    mtime_ns: int
    config: PlusConfig | None


_lock = threading.Lock()
_cached: _Cached | None = None


def load_plus_config() -> PlusConfig | None:
    """Retourne les réglages FCC+, ou ``None`` si FCC+ n'est pas configuré.

    Un fichier invalide désactive FCC+ et l'erreur est écrite dans le journal,
    pour ne jamais bloquer Claude Code à cause d'une faute de frappe.
    """
    global _cached
    path = plus_config_path()
    try:
        mtime_ns = path.stat().st_mtime_ns
    except FileNotFoundError:
        return None
    with _lock:
        if (
            _cached is not None
            and _cached.path == path
            and _cached.mtime_ns == mtime_ns
        ):
            return _cached.config
        config = _parse(path)
        _cached = _Cached(path, mtime_ns, config)
        return config


def _parse(path: Path) -> PlusConfig | None:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
        return PlusConfig.model_validate(data)
    except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
        logger.error(
            "FCC+ désactivé : le fichier {} est invalide ({})",
            path,
            error,
        )
        return None
