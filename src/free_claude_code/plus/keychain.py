"""Rangement des clés dans le Trousseau macOS (jamais en clair dans un fichier).

Chaque clé est un « mot de passe générique » du Trousseau de session :
service ``fccplus``, compte = nom de la clé (ex. ``NVIDIA_NIM_API_KEY``).
La valeur est transmise à la commande ``security`` par son entrée standard,
pour qu'elle n'apparaisse jamais dans la liste des processus.
"""

import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

KEYCHAIN_SERVICE = "fccplus"

# Clés gérées par FCC+, et la variable d'environnement FCC qui les reçoit.
NVIDIA_KEY = "NVIDIA_NIM_API_KEY"
GROQ_KEY = "GROQ_API_KEY"
GEMINI_KEY = "GEMINI_API_KEY"
FREELLMAPI_KEY = "FREELLMAPI_UNIFIED_KEY"
# Fournisseurs gratuits facultatifs : le nom dans le Trousseau est celui de FCC.
OTHER_KEYS = (
    "OPENROUTER_API_KEY",
    "MISTRAL_API_KEY",
    "CEREBRAS_API_KEY",
    "COHERE_API_KEY",
)
ALL_KEYS = (NVIDIA_KEY, GROQ_KEY, GEMINI_KEY, FREELLMAPI_KEY, *OTHER_KEYS)

type Runner = Callable[..., subprocess.CompletedProcess[str]]


class KeychainError(RuntimeError):
    """Le Trousseau a refusé l'opération (message en français, sans la valeur)."""


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


def _quote(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise KeychainError("Une clé ne peut pas contenir de retour à la ligne.")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


@dataclass(slots=True)
class MacKeychain:
    """Trousseau macOS réel, via la commande ``security``."""

    service: str = KEYCHAIN_SERVICE
    run: Runner = subprocess.run

    def get(self, name: str) -> str | None:
        result = self.run(
            ["security", "find-generic-password", "-s", self.service, "-a", name, "-w"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            return None
        value = result.stdout.rstrip("\n")
        return value or None

    def set(self, name: str, value: str) -> None:
        if not value.strip():
            raise KeychainError("La clé est vide.")
        command = (
            f"add-generic-password -U -s {_quote(self.service)} -a {_quote(name)} "
            f"-l {_quote(f'FCC+ — {name}')} -w {_quote(value.strip())}\n"
        )
        result = self.run(
            ["security", "-i"],
            input=command,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0 or self.get(name) != value.strip():
            raise KeychainError(
                "Le Trousseau macOS a refusé d'enregistrer la clé. "
                "Vérifie que ta session est déverrouillée, puis réessaie."
            )

    def delete(self, name: str) -> None:
        self.run(
            ["security", "delete-generic-password", "-s", self.service, "-a", name],
            capture_output=True,
            text=True,
            check=False,
        )


@dataclass(slots=True)
class MemoryStore:
    """Coffre en mémoire, pour les tests."""

    values: dict[str, str] = field(default_factory=dict)

    def get(self, name: str) -> str | None:
        return self.values.get(name)

    def set(self, name: str, value: str) -> None:
        if not value.strip():
            raise KeychainError("La clé est vide.")
        self.values[name] = value.strip()

    def delete(self, name: str) -> None:
        self.values.pop(name, None)


def collect(
    store: SecretStore, names: Mapping[str, str] | tuple[str, ...]
) -> dict[str, str]:
    """Les clés présentes dans le coffre, parmi ``names``."""
    found: dict[str, str] = {}
    for name in names:
        value = store.get(name)
        if value:
            found[name] = value
    return found
