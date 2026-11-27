"""État de l'installation FCC+ (sans aucun secret), dans ``~/.fcc/fccplus-etat.json``.

On y garde : les étapes de l'assistant déjà validées (pour reprendre où on en
était), le mode FreeLLMAPI choisi, le profil et le dossier de projet.
Les clés, elles, sont dans le Trousseau macOS (voir ``keychain.py``).
"""

import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from free_claude_code.config import paths
from free_claude_code.core.json_types import JsonValue, load_json_value

from .json_access import arr, obj, text

STATE_FILENAME = "fccplus-etat.json"
FREELLMAPI_APP_URL = "http://127.0.0.1:31415/v1"
FREELLMAPI_SERVICE_PORT = 3001
FREELLMAPI_SERVICE_URL = f"http://127.0.0.1:{FREELLMAPI_SERVICE_PORT}/v1"

type FreeLLMAPIMode = Literal["aucun", "app", "service"]
type StepStatus = Literal["a_faire", "valide", "passe"]


def plus_home() -> Path:
    """Logiciels installés par FCC+ (service FreeLLMAPI...)."""
    return Path.home() / ".local" / "share" / "fccplus"


def state_path() -> Path:
    return paths.config_dir_path() / STATE_FILENAME


@dataclass(slots=True)
class InstallationState:
    etapes: dict[str, StepStatus] = field(default_factory=dict)
    freellmapi_mode: FreeLLMAPIMode = "aucun"
    freellmapi_url: str = ""
    freellmapi_dossier: str = ""
    profil: str = ""
    dossier_projet: str = ""
    dernier_controle_catalogue: float = 0.0
    alertes_catalogue: list[str] = field(default_factory=list)
    # Dossiers de projet ajoutés dans l'interface (en plus de dossier_projet).
    projets: list[str] = field(default_factory=list)
    # Équipe d'agents FCC+ (phase 4a) dans les tâches lancées depuis l'application.
    equipe_active: bool = True
    # Analyse de vidéos (phase 4c) : voir video.py.
    video_moteur: str = "local"
    video_niveau: str = "econome"
    video_transcription: str = "groq"
    video_cookies: str = ""

    @property
    def assistant_termine(self) -> bool:
        return self.etapes.get("test_final") == "valide"


_lock = threading.Lock()


def _status(value: JsonValue) -> StepStatus | None:
    match value:
        case "a_faire":
            return "a_faire"
        case "valide":
            return "valide"
        case "passe":
            return "passe"
        case _:
            return None


def load_state() -> InstallationState:
    try:
        data = obj(load_json_value(state_path().read_text(encoding="utf-8")))
    except FileNotFoundError, ValueError:
        return InstallationState()
    etapes = {
        key: status
        for key, value in obj(data.get("etapes")).items()
        if (status := _status(value)) is not None
    }
    mode = data.get("freellmapi_mode")
    controle = data.get("dernier_controle_catalogue")
    return InstallationState(
        etapes=etapes,
        freellmapi_mode="app"
        if mode == "app"
        else "service"
        if mode == "service"
        else "aucun",
        freellmapi_url=text(data.get("freellmapi_url")),
        freellmapi_dossier=text(data.get("freellmapi_dossier")),
        profil=text(data.get("profil")),
        dossier_projet=text(data.get("dossier_projet")),
        dernier_controle_catalogue=float(controle)
        if isinstance(controle, int | float)
        else 0.0,
        projets=[text(p) for p in arr(data.get("projets")) if text(p)],
        equipe_active=data.get("equipe_active") is not False,
        video_moteur="gemini" if data.get("video_moteur") == "gemini" else "local",
        video_niveau=text(data.get("video_niveau")) or "econome",
        video_transcription="aucune"
        if data.get("video_transcription") == "aucune"
        else "groq",
        video_cookies=text(data.get("video_cookies")),
        alertes_catalogue=[
            text(a) for a in arr(data.get("alertes_catalogue")) if text(a)
        ],
    )


def save_state(state: InstallationState) -> None:
    path = state_path()
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(asdict(state), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temporary, path)
