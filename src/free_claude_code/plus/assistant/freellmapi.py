"""Étape 4 : FreeLLMAPI — ton app existante, ou le service léger installé par FCC+.

Service léger : FreeLLMAPI tourne comme simple programme Node (sans Electron).
Il crée lui-même sa clé de chiffrement (fichier protégé à côté de sa base) ;
les clés des fournisseurs lui sont données au démarrage par le superviseur ;
sa clé unique est lue dans sa base locale puis rangée dans le Trousseau.
"""

import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

import httpx

from ..installation import FREELLMAPI_APP_URL, plus_home
from ..json_access import arr, field, response_json
from .results import CheckLine, CheckResult
from .tools import find, search_path

APP_BUNDLE = Path("/Applications/FreeLLMAPI.app")
REPOSITORY = "https://github.com/tashfeenahmed/freellmapi.git"


def service_dir() -> Path:
    return plus_home() / "freellmapi"


def app_installed() -> bool:
    return APP_BUNDLE.exists()


def app_running() -> bool:
    try:
        return httpx.get(f"{FREELLMAPI_APP_URL}/models", timeout=3).status_code in (
            200,
            401,
        )
    except httpx.HTTPError:
        return False


def check_endpoint(base_url: str, key: str) -> CheckResult:
    """Le service répond-il avec cette clé unique ?"""
    key = key.strip()
    if not key.startswith("freellmapi-"):
        return CheckResult(
            False, "La clé unique de FreeLLMAPI commence par « freellmapi- »."
        )
    try:
        response = httpx.get(
            f"{base_url.rstrip('/')}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=15,
        )
    except httpx.HTTPError:
        return CheckResult(False, "FreeLLMAPI ne répond pas : est-il bien démarré ?")
    if response.status_code == 200:
        count = len(arr(field(response_json(response), "data")))
        return CheckResult(
            True,
            "FreeLLMAPI répond.",
            (CheckLine("Modèles disponibles", count > 0, str(count)),),
        )
    if response.status_code in (401, 403):
        return CheckResult(False, "Clé unique refusée par FreeLLMAPI.")
    return CheckResult(False, f"FreeLLMAPI a répondu {response.status_code}.")


def _run(args: list[str], cwd: Path, timeout: float = 1800) -> None:
    result = subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env={"PATH": search_path(), "HOME": str(Path.home())},
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout)[-400:])


def install_service(target: Path | None = None) -> list[str]:
    """Télécharge et compile FreeLLMAPI. Renvoie les étapes réussies (pour l'affichage)."""
    target = target or service_dir()
    git, npm = find("git"), find("npm")
    if git is None or npm is None:
        raise RuntimeError("Git et Node.js doivent être installés (étape 2).")
    done: list[str] = []
    if (target / ".git").exists():
        _run([git, "pull", "--ff-only"], target)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        _run([git, "clone", "--depth", "1", REPOSITORY, str(target)], target.parent)
    done.append("Téléchargement de FreeLLMAPI")
    _run([npm, "ci", "--no-audit", "--no-fund"], target)
    done.append("Installation de ses dépendances")
    _run([npm, "run", "build"], target)
    done.append("Compilation")
    return done


def database_path(target: Path | None = None) -> Path:
    return (target or service_dir()) / "server" / "data" / "freeapi.db"


def read_unified_key(target: Path | None = None) -> str | None:
    """Clé unique du service léger, lue dans sa base locale (lecture seule)."""
    path = database_path(target)
    if not path.exists():
        return None
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as connection:
        row: tuple[object, ...] | None = connection.execute(
            "SELECT value FROM settings WHERE key = 'unified_api_key'"
        ).fetchone()
    value = row[0] if row else None
    return value if isinstance(value, str) and value else None


def encryption_key_created(target: Path | None = None) -> bool:
    return ((target or service_dir()) / "server" / "data" / ".encryption-key").exists()
