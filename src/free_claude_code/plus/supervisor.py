"""Superviseur FCC+ : démarre FCC (et le service FreeLLMAPI) avec les clés du Trousseau.

FCC lit ses clés au démarrage. Le superviseur les lui donne par variables
d'environnement (prioritaires sur ``~/.fcc/.env``), si bien qu'aucune clé n'a
besoin d'être écrite dans un fichier. Quand une clé change, FCC est redémarré.
"""

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from loguru import logger

from free_claude_code.config.custom_providers import CUSTOM_PROVIDERS_ENV
from free_claude_code.config.env_files import dotenv_values_from_file
from free_claude_code.config.paths import managed_env_path

from .installation import FREELLMAPI_SERVICE_PORT, InstallationState
from .keychain import (
    FREELLMAPI_KEY,
    GEMINI_KEY,
    GROQ_KEY,
    NVIDIA_KEY,
    OTHER_KEYS,
    SecretStore,
)

# Clé du Trousseau -> variable d'environnement lue par FCC.
FCC_ENV_FROM_KEYCHAIN = {
    NVIDIA_KEY: "NVIDIA_NIM_API_KEY",
    GROQ_KEY: "GROQ_API_KEY",
    GEMINI_KEY: "GEMINI_API_KEY",
    **{name: name for name in OTHER_KEYS},
}
# Clé du Trousseau -> plateforme FreeLLMAPI.
FREELLMAPI_PLATFORMS = {NVIDIA_KEY: "nvidia", GROQ_KEY: "groq", GEMINI_KEY: "google"}
FREELLMAPI_NAME = "freellmapi"


def managed_custom_providers() -> list[dict[str, object]]:
    """Fournisseurs personnalisés enregistrés dans FCC (``~/.fcc/.env``)."""
    path = managed_env_path()
    if not path.is_file():
        return []
    raw = dotenv_values_from_file(path).get(CUSTOM_PROVIDERS_ENV) or ""
    try:
        data: object = json.loads(raw) if raw.strip() else []
    except ValueError:
        return []
    return (
        [item for item in data if isinstance(item, dict)]
        if isinstance(data, list)
        else []
    )


def fcc_environment(
    store: SecretStore,
    base: Mapping[str, str],
    custom_providers: list[dict[str, object]],
    *,
    port: int = 8082,
) -> dict[str, str]:
    """Environnement de FCC : celui du superviseur + les clés du Trousseau.

    Le port est imposé : une variable PORT héritée (posée par un autre outil
    pour FCC+ lui-même) ne doit pas déplacer FCC.
    """
    env = dict(base)
    env["PORT"] = str(port)
    for secret, variable in FCC_ENV_FROM_KEYCHAIN.items():
        value = store.get(secret)
        if value:
            env[variable] = value
    unified = store.get(FREELLMAPI_KEY)
    if unified and custom_providers:
        providers = [dict(item) for item in custom_providers]
        for item in providers:
            name = str(item.get("display_name", "")).casefold()
            if name == FREELLMAPI_NAME:
                item["api_keys"] = [unified]
                item.pop("api_key", None)
        env[CUSTOM_PROVIDERS_ENV] = json.dumps(providers, ensure_ascii=False)
    return env


def freellmapi_environment(
    store: SecretStore, base: Mapping[str, str], port: int = FREELLMAPI_SERVICE_PORT
) -> dict[str, str]:
    """Environnement du service FreeLLMAPI : les clés des fournisseurs lui sont
    données au démarrage (configuration déclarative), jamais écrites en clair."""
    keys = [
        {"platform": platform, "key": value, "label": "fccplus"}
        for secret, platform in FREELLMAPI_PLATFORMS.items()
        if (value := store.get(secret))
    ]
    env = dict(base)
    env.update({"HOST": "127.0.0.1", "PORT": str(port)})
    env.pop("NODE_ENV", None)
    if keys:
        env["FREEAPI_CONFIG_JSON"] = json.dumps({"keys": keys})
    return env


@dataclass(slots=True)
class ManagedProcess:
    """Un service démarré par FCC+ (arrêté proprement avec lui)."""

    name: str
    command: Callable[[], list[str]]
    environment: Callable[[], dict[str, str]]
    health_url: str
    cwd: Path | None = None
    log_path: Path | None = None
    _process: subprocess.Popen[bytes] | None = field(default=None, init=False)

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    @property
    def external(self) -> bool:
        """Vrai si le service répond alors que FCC+ ne l'a pas démarré."""
        return not self.running and self.healthy()

    def healthy(self) -> bool:
        try:
            return httpx.get(self.health_url, timeout=2).status_code < 500
        except httpx.HTTPError:
            return False

    def start(self) -> None:
        if self.running:
            return
        if self.healthy():
            logger.warning("FCC+ : {} tourne déjà (lancé en dehors de FCC+)", self.name)
            return
        handle = None
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            handle = self.log_path.open("ab")
        logger.info("FCC+ : démarrage de {}", self.name)
        self._process = subprocess.Popen(
            self.command(),
            cwd=self.cwd,
            env=self.environment(),
            stdin=subprocess.DEVNULL,
            stdout=handle if handle is not None else subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )

    def stop(self, timeout: float = 15) -> None:
        process = self._process
        self._process = None
        if process is None or process.poll() is not None:
            return
        logger.info("FCC+ : arrêt de {}", self.name)
        process.terminate()
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(5)

    def restart(self) -> None:
        self.stop()
        self.start()

    def wait_healthy(self, timeout: float = 60) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._process is not None and self._process.poll() is not None:
                return False
            if self.healthy():
                return True
            time.sleep(0.5)
        return False


def fcc_server_command() -> list[str]:
    """``fcc-server`` de la même installation que FCC+."""
    candidate = Path(sys.executable).parent / "fcc-server"
    return [str(candidate)] if candidate.exists() else ["fcc-server"]


class Supervisor:
    """Possède les services démarrés par FCC+."""

    def __init__(
        self,
        store: SecretStore,
        state_loader: Callable[[], InstallationState],
        *,
        fcc_port: int = 8082,
        log_dir: Path | None = None,
    ) -> None:
        self._store = store
        self._state_loader = state_loader
        self._lock = threading.Lock()
        self.fcc = ManagedProcess(
            name="FCC",
            command=fcc_server_command,
            environment=lambda: fcc_environment(
                self._store, os.environ, managed_custom_providers(), port=fcc_port
            ),
            health_url=f"http://127.0.0.1:{fcc_port}/health",
            log_path=log_dir / "fcc.log" if log_dir else None,
        )
        self.freellmapi = ManagedProcess(
            name="FreeLLMAPI",
            command=lambda: ["node", "dist/index.js"],
            environment=lambda: freellmapi_environment(self._store, os.environ),
            health_url=f"http://127.0.0.1:{FREELLMAPI_SERVICE_PORT}/v1/models",
            log_path=log_dir / "freellmapi.log" if log_dir else None,
        )

    def start_all(self) -> bool:
        """Démarre les services ; vrai si FCC répond."""
        with self._lock:
            state = self._state_loader()
            if state.freellmapi_mode == "service" and state.freellmapi_dossier:
                self.freellmapi.cwd = Path(state.freellmapi_dossier) / "server"
                self.freellmapi.start()
                self.freellmapi.wait_healthy(90)
            self.fcc.start()
            return self.fcc.wait_healthy(120)

    def restart_fcc(self) -> bool:
        """À appeler quand une clé change : FCC relit tout au redémarrage."""
        with self._lock:
            self.fcc.restart()
            return self.fcc.wait_healthy(120)

    def restart_freellmapi(self) -> bool:
        with self._lock:
            state = self._state_loader()
            if state.freellmapi_mode != "service" or not state.freellmapi_dossier:
                return False
            self.freellmapi.cwd = Path(state.freellmapi_dossier) / "server"
            self.freellmapi.restart()
            return self.freellmapi.wait_healthy(90)

    def stop_all(self) -> None:
        with self._lock:
            self.fcc.stop()
            self.freellmapi.stop()
