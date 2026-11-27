"""Lanceur des scripts du plugin Watch dans les sessions Claude Code de FCC+.

Il est appelé par le petit ``python3`` que FCC+ place en tête du PATH des
sessions (voir ``video.py``), avec ``python3 -I`` : ce fichier n'utilise que
la bibliothèque standard. Pour un script qui n'appartient pas à Watch, il
passe la main sans rien changer. Pour Watch, il :

- applique les réglages FCC+ (moteur, niveau de détail, transcription, cookies) ;
- refuse WhisperX (modèle local trop lourd), les offres payantes, les cookies
  du navigateur et le moteur Gemini tant qu'il n'est pas activé ;
- limite le nombre d'images selon le niveau choisi (économe par défaut) ;
- fournit à Watch seulement les clés utiles, lues dans le Trousseau macOS.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

KEYCHAIN_SERVICE = "fccplus"
ALLOWED_KEYS = frozenset({"GROQ_API_KEY", "GEMINI_API_KEY"})
# Seuls ces scripts de Watch reçoivent les clés (analyse et vérification).
SCRIPTS_WITH_KEYS = frozenset({"watch.py", "setup.py"})
CLOUD_KEYS = ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY")

WHISPERX = (
    "la transcription locale WhisperX est désactivée dans FCC+ (trop lourde pour "
    "ce Mac). Les vidéos sans sous-titres passent par Groq : Réglages → Vidéo."
)
PAID = "OpenAI est une offre payante, exclue par FCC+. Utilise Groq (gratuit)."
GROQ_OFF = (
    "la transcription Groq n'est pas activée ou la clé Groq manque : "
    "Réglages → Vidéo, ou Réglages → Fournisseurs et clés."
)
GEMINI_OFF = (
    "le moteur Gemini n'est pas activé (la vidéo serait envoyée à Google). "
    "Pour l'activer : Réglages → Vidéo. Sinon, relance sans --engine."
)
BROWSER_COOKIES = (
    "les cookies du navigateur ne sont jamais utilisés (ils donnent accès à tes "
    "comptes). Seul un fichier de cookies d'un compte secondaire peut être "
    "activé : Réglages → Vidéo."
)
COOKIES_OFF = (
    "ce fichier de cookies n'est pas celui activé dans Réglages → Vidéo. "
    "Relance sans --cookies."
)
TOO_MANY = (
    "le niveau « token-burner » envoie des centaines d'images et épuiserait le "
    "quota gratuit. Utilise --detail balanced au plus, ou --start/--end pour "
    "cibler un passage."
)


@dataclass(frozen=True, slots=True)
class WatchSettings:
    """Réglages vidéo écrits par FCC+ dans ``reglages.json`` (aucun secret)."""

    engine: str = "local"
    detail: str = "efficient"
    max_frames: int = 20
    backend: str = "none"
    cookies: str = ""
    keys: tuple[str, ...] = ()


class Refusal(Exception):
    """Option refusée par FCC+ ; le message est en français."""


def settings_path() -> Path:
    return Path.home() / ".local" / "share" / "fccplus" / "video" / "reglages.json"


def _string(data: Mapping[str, object], name: str, default: str) -> str:
    value = data.get(name)
    return value if isinstance(value, str) else default


def load_settings(path: Path) -> WatchSettings:
    """Lit les réglages ; en cas de doute, les plus prudents (local, économe)."""
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return WatchSettings()
    if not isinstance(raw, dict):
        return WatchSettings()
    data: dict[str, object] = {str(k): v for k, v in raw.items()}
    frames = data.get("max_frames")
    keys = data.get("keys")
    return WatchSettings(
        engine="gemini" if data.get("engine") == "gemini" else "local",
        detail=_string(data, "detail", "efficient"),
        max_frames=frames if isinstance(frames, int) and frames >= 0 else 20,
        backend="groq" if data.get("backend") == "groq" else "none",
        cookies=_string(data, "cookies", ""),
        keys=tuple(
            k for k in (keys if isinstance(keys, list) else []) if k in ALLOWED_KEYS
        ),
    )


def options(args: list[str]) -> dict[str, str]:
    """Les options longues (``--nom valeur`` ou ``--nom=valeur``) ; "" sans valeur."""
    found: dict[str, str] = {}
    for index, arg in enumerate(args):
        if not arg.startswith("--"):
            continue
        name, equal, value = arg.partition("=")
        if not equal and index + 1 < len(args) and not args[index + 1].startswith("-"):
            value = args[index + 1]
        found[name] = value
    return found


def _same_file(a: str, b: str) -> bool:
    return Path(a).expanduser().resolve() == Path(b).expanduser().resolve()


def plan(script: str, args: list[str], settings: WatchSettings) -> list[str]:
    """Les arguments à passer au script de Watch, ou ``Refusal``."""
    opts = options(args)
    if script == "setup.py":
        backend = opts.get("--backend")
        if "--install-whisperx" in opts or backend == "whisperx":
            raise Refusal(WHISPERX)
        if backend == "openai":
            raise Refusal(PAID)
        return args
    if script != "watch.py":
        return args

    engine = opts.get("--engine")
    if engine is not None and engine != "local" and settings.engine != "gemini":
        raise Refusal(GEMINI_OFF)
    whisper = opts.get("--whisper")
    if whisper == "whisperx":
        raise Refusal(WHISPERX)
    if whisper is not None and whisper != "groq":
        raise Refusal(PAID)
    if whisper == "groq" and settings.backend != "groq":
        raise Refusal(GROQ_OFF)
    if "--cookies-from-browser" in opts:
        raise Refusal(BROWSER_COOKIES)
    if "--cookies" in opts and not (
        settings.cookies and _same_file(opts["--cookies"], settings.cookies)
    ):
        raise Refusal(COOKIES_OFF)
    detail = opts.get("--detail") or settings.detail
    if detail == "token-burner":
        raise Refusal(TOO_MANY)

    uses_gemini = settings.engine == "gemini" and engine != "local"
    if (
        not uses_gemini
        and detail != "transcript"
        and settings.max_frames > 0
        and "--max-frames" not in opts
    ):
        return [*args, "--max-frames", str(settings.max_frames)]
    return args


def environment(
    settings: WatchSettings, base: Mapping[str, str], secrets: Mapping[str, str]
) -> dict[str, str]:
    """Variables pour Watch : réglages FCC+ (prioritaires sur ~/.config/watch/.env)."""
    env = {k: v for k, v in base.items() if k not in CLOUD_KEYS}
    env |= {
        "WATCH_ENGINE": settings.engine,
        "WATCH_DETAIL": settings.detail,
        "WATCH_WHISPER_BACKEND": settings.backend,
        "WATCH_COOKIES_FILE": settings.cookies,
        "WATCH_COOKIES_FROM_BROWSER": "",
    }
    env |= {k: v for k, v in secrets.items() if k in settings.keys}
    return env


def plugin_roots(env: Mapping[str, str]) -> list[Path]:
    config = env.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return [(Path(config).expanduser() / "plugins").resolve()]


def is_watch_script(path: Path, roots: list[Path]) -> bool:
    """Vrai pour ``…/plugins/…/skills/watch/scripts/<script>.py`` d'un plugin installé."""
    resolved = path.resolve()
    parts = resolved.parent.parts
    return (
        resolved.suffix == ".py"
        and parts[-3:] == ("skills", "watch", "scripts")
        and any(resolved.is_relative_to(root) for root in roots)
    )


def read_key(name: str) -> str | None:
    result = subprocess.run(
        ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", name, "-w"],
        capture_output=True,
        text=True,
        check=False,
    )
    value = result.stdout.rstrip("\n") if result.returncode == 0 else ""
    return value or None


def main(
    argv: list[str],
    *,
    run: Callable[[str, list[str], dict[str, str]], None] = os.execve,
    key_reader: Callable[[str], str | None] = read_key,
    settings_file: Path | None = None,
) -> int:
    python = sys.executable
    env = dict(os.environ)
    if not argv or not is_watch_script(Path(argv[0]), plugin_roots(env)):
        run(python, [python, *argv], env)
        return 0
    script = Path(argv[0])
    settings = load_settings(settings_file or settings_path())
    try:
        args = plan(script.name, argv[1:], settings)
    except Refusal as refusal:
        print(f"FCC+ : {refusal}", file=sys.stderr)
        return 2
    secrets: dict[str, str] = {}
    if script.name in SCRIPTS_WITH_KEYS:
        for name in settings.keys:
            value = key_reader(name)
            if value:
                secrets[name] = value
    run(python, [python, str(script), *args], environment(settings, env, secrets))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
