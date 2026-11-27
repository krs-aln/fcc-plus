"""Analyse de vidéos (phase 4c) : branche le plugin Watch sur FCC+.

Watch (https://github.com/bradautomates/claude-video, MIT) lance ses scripts
avec ``python3``. Sur ce Mac, c'est le Python 3.9 du système, trop ancien.
FCC+ place donc en tête du PATH des sessions Claude Code qu'il lance un petit
``python3`` qui appelle un Python récent (celui de FCC+). Pour les scripts de
Watch, il passe par ``video_launcher.py``, qui applique les réglages ci-dessous
et ne fournit les clés Groq / Gemini qu'à Watch.

Les images extraites sont lues par Claude Code : le routage vision du proxy
(phase 1) les envoie au modèle « vision ». La parole vient des sous-titres de
la vidéo, sinon de Groq. Gemini, qui regarde la vidéo entière, reste une option.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from free_claude_code.core.json_types import JsonObject

from .assistant import tools
from .installation import InstallationState, plus_home
from .keychain import GEMINI_KEY, GROQ_KEY, SecretStore

ENGINES = ("local", "gemini")
TRANSCRIPTIONS = ("groq", "aucune")
# Niveau FCC+ -> (niveau Watch, nombre maximal d'images, libellé, explication)
LEVELS: dict[str, tuple[str, int, str, str]] = {
    "econome": (
        "efficient",
        20,
        "Économe",
        "Jusqu'à 20 images par vidéo + la transcription. Ménage le quota gratuit.",
    ),
    "equilibre": (
        "balanced",
        50,
        "Équilibré",
        "Jusqu'à 50 images choisies aux changements de scène. Plus précis, plus lent.",
    ),
    "transcription": (
        "transcript",
        0,
        "Transcription seule",
        "Aucune image : seulement ce qui est dit. Le plus rapide.",
    ),
}
WATCH_CONFIG_KEYS = (
    "SETUP_COMPLETE",
    "WATCH_ENGINE",
    "WATCH_DETAIL",
    "WATCH_WHISPER_BACKEND",
    "WATCH_COOKIES_FILE",
    "WATCH_COOKIES_FROM_BROWSER",
)
TOOLS = ("ffmpeg", "ffprobe", "yt-dlp")
# Courte vidéo publique (19 s, sous-titrée) pour le test réel.
TEST_VIDEO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
TEST_TIMEOUT = 180


class VideoError(ValueError):
    """Réglage vidéo refusé ; le message est en français."""


@dataclass(frozen=True, slots=True)
class VideoPaths:
    home: Path
    watch_config: Path
    plugins: Path

    @property
    def shim_dir(self) -> Path:
        return self.home / "bin"

    @property
    def shim(self) -> Path:
        return self.shim_dir / "python3"

    @property
    def settings(self) -> Path:
        return self.home / "reglages.json"


def default_paths() -> VideoPaths:
    claude = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return VideoPaths(
        home=plus_home() / "video",
        watch_config=Path.home() / ".config" / "watch" / ".env",
        plugins=Path(claude).expanduser() / "plugins",
    )


def recent_python() -> Path:
    """Le Python de base de FCC+ (3.14) : récent, et sans les paquets du projet."""
    base = Path(sys.base_prefix) / "bin" / "python3"
    return base if base.exists() else Path(sys.executable)


def launcher_path() -> Path:
    return Path(__file__).with_name("video_launcher.py")


# ---------------------------------------------------------------- réglages


def effective(state: InstallationState, store: SecretStore) -> JsonObject:
    """Réglages transmis au lanceur : seulement ce qui est activé ET possible."""
    detail, frames, _label, _why = LEVELS.get(state.video_niveau, LEVELS["econome"])
    gemini = state.video_moteur == "gemini" and bool(store.get(GEMINI_KEY))
    groq = state.video_transcription == "groq" and bool(store.get(GROQ_KEY))
    keys: list[str] = []
    if groq:
        keys.append(GROQ_KEY)
    if gemini:
        keys.append(GEMINI_KEY)
    return {
        "engine": "gemini" if gemini else "local",
        "detail": detail,
        "max_frames": frames,
        "backend": "groq" if groq else "none",
        "cookies": state.video_cookies,
        "keys": list(keys),
    }


def update(
    state: InstallationState, payload: JsonObject, store: SecretStore
) -> InstallationState:
    """Applique un changement de réglage venu de l'interface, après vérification."""
    engine = payload.get("moteur")
    if isinstance(engine, str):
        if engine not in ENGINES:
            raise VideoError("Moteur inconnu.")
        if engine == "gemini" and not store.get(GEMINI_KEY):
            raise VideoError(
                "Ajoute d'abord ta clé Gemini (Réglages → Fournisseurs et clés)."
            )
        state.video_moteur = engine
    level = payload.get("niveau")
    if isinstance(level, str):
        if level not in LEVELS:
            raise VideoError("Niveau inconnu.")
        state.video_niveau = level
    transcription = payload.get("transcription")
    if isinstance(transcription, str):
        if transcription not in TRANSCRIPTIONS:
            raise VideoError("Choix de transcription inconnu.")
        if transcription == "groq" and not store.get(GROQ_KEY):
            raise VideoError(
                "Ajoute d'abord ta clé Groq (Réglages → Fournisseurs et clés)."
            )
        state.video_transcription = transcription
    cookies = payload.get("cookies")
    if isinstance(cookies, str):
        state.video_cookies = check_cookie_file(cookies)
    return state


def check_cookie_file(raw: str) -> str:
    """ "" (désactivé) ou le chemin complet d'un fichier de cookies lisible."""
    value = raw.strip()
    if not value:
        return ""
    if any(c in value for c in "\"'\r\n"):
        raise VideoError("Ce chemin contient des caractères non pris en charge.")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise VideoError("Indique le chemin complet du fichier (il commence par /).")
    if not path.is_file() or not os.access(path, os.R_OK):
        raise VideoError("Ce fichier de cookies est introuvable ou illisible.")
    return str(path.resolve())


# ---------------------------------------------------------------- fichiers


def shim_text(python: Path, launcher: Path) -> str:
    py, run = shlex.quote(str(python)), shlex.quote(str(launcher))
    return (
        "#!/bin/sh\n"
        "# Créé par FCC+ (analyse vidéo) : Python récent pour les sessions Claude Code.\n"
        "# Les scripts .py passent par le lanceur FCC+ (réglages et clés de Watch).\n"
        'case "$1" in\n'
        f'  *.py) exec {py} -I {run} "$@" ;;\n'
        "esac\n"
        f'exec {py} "$@"\n'
    )


def _write_private(path: Path, content: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(content)
    os.chmod(temporary, mode)
    os.replace(temporary, path)


def write_watch_config(path: Path, values: dict[str, str]) -> None:
    """Met à jour ``~/.config/watch/.env`` sans toucher aux autres lignes.

    On n'y écrit jamais de clé : elles restent dans le Trousseau.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = ["# Réglages du plugin Watch. Les clés sont dans le Trousseau (FCC+)."]
    kept = [line for line in lines if line.partition("=")[0].strip() not in values]
    kept += [f'{key}="{value}"' for key, value in values.items()]
    _write_private(path, "\n".join(kept) + "\n")


def prepare(
    state: InstallationState,
    store: SecretStore,
    paths: VideoPaths | None = None,
    python: Path | None = None,
) -> None:
    """Écrit le petit ``python3``, les réglages du lanceur et ceux de Watch."""
    where = paths or default_paths()
    settings = effective(state, store)
    _write_private(
        where.settings, json.dumps(settings, ensure_ascii=False, indent=2) + "\n"
    )
    _write_private(
        where.shim, shim_text(python or recent_python(), launcher_path()), 0o755
    )
    write_watch_config(
        where.watch_config,
        {
            "SETUP_COMPLETE": "true",
            "WATCH_ENGINE": str(settings["engine"]),
            "WATCH_DETAIL": str(settings["detail"]),
            "WATCH_WHISPER_BACKEND": str(settings["backend"]),
            "WATCH_COOKIES_FILE": state.video_cookies,
            "WATCH_COOKIES_FROM_BROWSER": "",
        },
    )


def session_path(base: str, paths: VideoPaths | None = None) -> str:
    """PATH des sessions : le petit ``python3`` de FCC+ passe en premier."""
    where = paths or default_paths()
    if not where.shim.exists():
        return base
    return os.pathsep.join([str(where.shim_dir), base])


# ---------------------------------------------------------------- état


def find_watch(plugins: Path) -> Path | None:
    """Le dossier ``scripts`` de la version installée la plus récente de Watch."""
    found = sorted(
        plugins.glob("cache/*/watch/*/skills/watch/scripts/watch.py"),
        key=lambda p: p.stat().st_mtime,
    )
    return found[-1].parent if found else None


def _version(scripts: Path) -> str:
    match = re.search(r"/watch/([^/]+)/skills/", str(scripts))
    return match.group(1) if match else "?"


def status(
    state: InstallationState, store: SecretStore, paths: VideoPaths | None = None
) -> list[JsonObject]:
    where = paths or default_paths()
    scripts = find_watch(where.plugins)
    lines: list[JsonObject] = [
        {
            "nom": "Plugin Watch",
            "ok": scripts is not None,
            "detail": f"Version {_version(scripts)} installée"
            if scripts
            else "Absent : installe « watch » depuis l'onglet Plugins.",
        },
        {
            "nom": "Python récent",
            "ok": where.shim.exists(),
            "detail": f"Python {sys.version_info.major}.{sys.version_info.minor} "
            "de FCC+ (celui du Mac est trop ancien pour Watch)"
            if where.shim.exists()
            else "Pas encore préparé : redémarre FCC+.",
        },
    ]
    missing = [name for name in TOOLS if tools.find(name) is None]
    lines.append(
        {
            "nom": "Outils vidéo",
            "ok": not missing,
            "detail": "FFmpeg et yt-dlp présents"
            if not missing
            else f"Manquants : {', '.join(missing)}. Relance l'étape 2 de l'assistant.",
        }
    )
    has_groq = bool(store.get(GROQ_KEY))
    if state.video_transcription == "groq":
        lines.append(
            {
                "nom": "Transcription",
                "ok": has_groq,
                "detail": "Sous-titres de la vidéo, sinon Groq (gratuit)"
                if has_groq
                else "Clé Groq absente : sans sous-titres, pas de transcription.",
            }
        )
    else:
        lines.append(
            {
                "nom": "Transcription",
                "ok": True,
                "detail": "Sous-titres de la vidéo seulement",
            }
        )
    if state.video_moteur == "gemini":
        has_gemini = bool(store.get(GEMINI_KEY))
        lines.append(
            {
                "nom": "Moteur",
                "ok": has_gemini,
                "detail": "Gemini regarde la vidéo (elle est envoyée à Google)"
                if has_gemini
                else "Gemini choisi mais clé absente : analyse sur ce Mac.",
            }
        )
    return lines


def view(state: InstallationState, store: SecretStore) -> JsonObject:
    return {
        "reglages": {
            "moteur": state.video_moteur,
            "niveau": state.video_niveau,
            "transcription": state.video_transcription,
            "cookies": state.video_cookies,
        },
        "niveaux": [
            {"id": key, "label": label, "description": why}
            for key, (_d, _f, label, why) in LEVELS.items()
        ],
        "cles": {
            "groq": bool(store.get(GROQ_KEY)),
            "gemini": bool(store.get(GEMINI_KEY)),
        },
        "etat": status(state, store),
    }


def verify(paths: VideoPaths | None = None) -> tuple[bool, str]:
    """Test réel : Watch lit une courte vidéo sous-titrée (texte seulement)."""
    where = paths or default_paths()
    scripts = find_watch(where.plugins)
    if scripts is None:
        return False, "Le plugin Watch n'est pas installé (onglet Plugins)."
    if not where.shim.exists():
        return False, "Le Python de FCC+ n'est pas prêt : redémarre FCC+."
    env = dict(os.environ) | {"PATH": session_path(tools.search_path(), where)}
    work = where.home / "essai"
    work.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            [
                str(where.shim),
                str(scripts / "watch.py"),
                TEST_VIDEO,
                "--engine",
                "local",
                "--detail",
                "transcript",
                "--out-dir",
                str(work),
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=TEST_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, "La vidéo de test n'a pas répondu à temps (connexion ?)."
    finally:
        _clean(work)
    if result.returncode == 0 and "elephants" in result.stdout:
        return True, "Watch fonctionne : la vidéo de test a été lue et transcrite."
    detail = (result.stderr or result.stdout).strip().splitlines()[-1:]
    return False, "Échec de la lecture de la vidéo de test" + (
        f" : {detail[0][:300]}" if detail else "."
    )


def _clean(work: Path) -> None:
    """Supprime le dossier de travail de l'essai (créé par FCC+ lui-même)."""
    shutil.rmtree(work, ignore_errors=True)
