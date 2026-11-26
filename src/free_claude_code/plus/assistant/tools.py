"""Étape 2 : outils nécessaires — détection, puis installation après accord.

Tout s'installe dans le dossier personnel (``~/.local/bin``, ``~/.local/share/
fccplus``), sans mot de passe administrateur. Seul Git passe par l'installeur
d'Apple (outils de ligne de commande Xcode), qui demande lui-même l'accord.
"""

import hashlib
import io
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx
from loguru import logger

from ..installation import plus_home
from ..json_access import arr, field, response_json, text
from .results import CheckLine, CheckResult, from_lines


def user_bin() -> Path:
    return Path.home() / ".local" / "bin"


def search_path() -> str:
    """PATH de l'utilisateur, complété (à la fin) par les dossiers où FCC+ et les
    installeurs officiels déposent les outils. Les réglages de l'utilisateur
    passent toujours en premier (ex. une version de Node choisie par lui)."""
    extra = [
        str(user_bin()),
        str(Path.home() / ".deno" / "bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
    ]
    current = [part for part in os.environ.get("PATH", "").split(os.pathsep) if part]
    return os.pathsep.join(dict.fromkeys([*current, *extra]))


def find(binary: str) -> str | None:
    return shutil.which(binary, path=search_path())


def version_of(binary: str, *args: str) -> str | None:
    path = find(binary)
    if path is None:
        return None
    try:
        result = subprocess.run(
            [path, *(args or ("--version",))],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    text = (result.stdout or result.stderr).strip()
    match = re.search(r"\d+(?:\.\d+)+", text)
    return match.group(0) if match else (text.splitlines()[0] if text else "?")


def _at_least(version: str | None, minimum: tuple[int, ...]) -> bool:
    if version is None:
        return False
    parts: list[str] = re.findall(r"\d+", version)
    numbers = tuple(int(part) for part in parts[: len(minimum)])
    return numbers >= minimum


@dataclass(frozen=True, slots=True)
class Tool:
    id: str
    label: str
    binary: str
    purpose: str
    minimum: tuple[int, ...] = ()
    version_args: tuple[str, ...] = ()
    install_label: str = "Installer"
    optional: bool = False


TOOLS: tuple[Tool, ...] = (
    Tool("uv", "uv", "uv", "gestionnaire Python de FCC"),
    Tool("node", "Node.js 20+", "node", "fait tourner FreeLLMAPI", minimum=(20, 18)),
    Tool(
        "git",
        "Git",
        "git",
        "mises à jour de FCC+",
        install_label="Ouvrir l'installeur d'Apple",
    ),
    Tool(
        "ffmpeg",
        "FFmpeg",
        "ffmpeg",
        "images et son des vidéos",
        version_args=("-version",),
    ),
    Tool("yt-dlp", "yt-dlp", "yt-dlp", "téléchargement des vidéos"),
    Tool("deno", "Deno", "deno", "requis par yt-dlp pour YouTube"),
    Tool("claude", "Claude Code", "claude", "l'agent qui code"),
)


def check_tools() -> CheckResult:
    lines = [
        CheckLine(
            "Python",
            sys.version_info >= (3, 14),
            f"{platform.python_version()} (fourni par uv)",
        )
    ]
    for tool in TOOLS:
        version = version_of(tool.binary, *tool.version_args)
        ok = version is not None and (
            not tool.minimum or _at_least(version, tool.minimum)
        )
        if version is None:
            detail = f"manquant — {tool.purpose}"
        elif not ok:
            detail = f"version {version} trop ancienne (minimum {'.'.join(map(str, tool.minimum))})"
        else:
            detail = f"version {version}"
        lines.append(
            CheckLine(
                tool.label,
                ok,
                detail,
                action="" if ok else f"installer:{tool.id}",
                action_label="" if ok else tool.install_label,
                optional=tool.optional,
            )
        )
    return from_lines(
        lines,
        "Tous les outils sont prêts.",
        "Des outils manquent : clique sur « Installer » à côté de chacun.",
    )


# ---------------------------------------------------------------------------
# Installation (toujours déclenchée par un clic de l'utilisateur).
# ---------------------------------------------------------------------------

type Installer = Callable[[], str]


class InstallError(RuntimeError):
    """Échec d'installation, avec un message en français."""


def _arch() -> str:
    return "arm64" if platform.machine() == "arm64" else "x64"


def _download(url: str, timeout: float = 600) -> bytes:
    logger.info("FCC+ : téléchargement {}", url)
    response = httpx.get(url, follow_redirects=True, timeout=timeout)
    if response.status_code != 200:
        raise InstallError(
            f"Téléchargement impossible ({response.status_code}) : {url}"
        )
    return response.content


def _link(target: Path, name: str) -> None:
    destination = user_bin() / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{name}.{os.getpid()}.lien")
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    os.replace(temporary, destination)


def _run_script(url: str, *, shell: str = "sh", args: tuple[str, ...] = ()) -> None:
    script = _download(url).decode("utf-8")
    result = subprocess.run(
        [shell, "-s", "--", *args],
        input=script,
        text=True,
        capture_output=True,
        env={**os.environ, "PATH": search_path()},
        timeout=900,
        check=False,
    )
    if result.returncode != 0:
        raise InstallError(
            "L'installeur officiel a échoué : "
            + (result.stderr or result.stdout)[-300:]
        )


def install_uv() -> str:
    _run_script("https://astral.sh/uv/install.sh")
    return "uv installé dans ~/.local/bin."


def install_node() -> str:
    """Dernière version LTS de Node.js, vérifiée par son empreinte officielle."""
    index = arr(
        response_json(httpx.get("https://nodejs.org/dist/index.json", timeout=30))
    )
    version = next(
        text(field(entry, "version"))
        for entry in index
        if field(entry, "lts") and text(field(entry, "version")).startswith("v2")
    )
    name = f"node-{version}-darwin-{_arch()}.tar.gz"
    base = f"https://nodejs.org/dist/{version}"
    sums = _download(f"{base}/SHASUMS256.txt").decode()
    expected = next(
        line.split()[0] for line in sums.splitlines() if line.endswith(name)
    )
    archive = _download(f"{base}/{name}")
    if hashlib.sha256(archive).hexdigest() != expected:
        raise InstallError(
            "Le fichier Node.js téléchargé est corrompu (empreinte fausse)."
        )
    target = plus_home() / "node"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")
    folder = target / name.removesuffix(".tar.gz")
    for binary in ("node", "npm", "npx"):
        _link(folder / "bin" / binary, binary)
    return f"Node.js {version} installé dans ~/.local/share/fccplus/node."


def install_git() -> str:
    subprocess.run(["xcode-select", "--install"], check=False)
    return (
        "La fenêtre d'Apple s'est ouverte : accepte l'installation des outils de "
        "ligne de commande, attends la fin, puis clique sur « Vérifier »."
    )


def _install_zip_binary(
    url: str, binary: str, expected_size: int | None = None
) -> Path:
    archive = _download(url)
    if expected_size is not None and len(archive) != expected_size:
        raise InstallError(f"Téléchargement de {binary} incomplet : réessaie.")
    target = plus_home() / "bin"
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        member = next(n for n in bundle.namelist() if n.rsplit("/", 1)[-1] == binary)
        path = target / binary
        # Écriture dans un fichier temporaire puis remplacement : jamais de
        # programme à moitié écrit, même si deux installations se croisent.
        temporary = target / f".{binary}.{os.getpid()}.tmp"
        temporary.write_bytes(bundle.read(member))
    temporary.chmod(0o755)
    os.replace(temporary, path)
    _link(path, binary)
    return path


EVERMEET_INFO = "https://evermeet.cx/ffmpeg/info/{binary}/release"


def _evermeet_zip(binary: str) -> tuple[str, int | None]:
    """Adresse du zip de la dernière version, via l'API d'info d'evermeet.cx
    (l'ancienne adresse « getrelease » répond désormais 410)."""
    info = response_json(httpx.get(EVERMEET_INFO.format(binary=binary), timeout=30))
    url = text(field(info, "download", "zip", "url"))
    if not url.startswith("https://evermeet.cx/"):
        raise InstallError(f"Adresse de téléchargement de {binary} introuvable.")
    size = field(info, "download", "zip", "size")
    return url, size if isinstance(size, int) else None


def install_ffmpeg() -> str:
    # Versions statiques macOS (Intel ; tournent aussi sur Apple Silicon via
    # Rosetta) publiées par evermeet.cx, la source indiquée par ffmpeg.org.
    for binary in ("ffmpeg", "ffprobe"):
        url, size = _evermeet_zip(binary)
        _install_zip_binary(url, binary, size)
    version = version_of("ffmpeg", "-version") or "?"
    return f"FFmpeg {version} et FFprobe installés dans ~/.local/bin."


def install_ytdlp() -> str:
    uv = find("uv")
    if uv is None:
        raise InstallError("Installe d'abord uv.")
    result = subprocess.run(
        [uv, "tool", "install", "--upgrade", "yt-dlp"],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if result.returncode != 0:
        raise InstallError(
            "Installation de yt-dlp impossible : " + result.stderr[-300:]
        )
    return "yt-dlp installé dans ~/.local/bin."


def install_deno() -> str:
    machine = "aarch64" if _arch() == "arm64" else "x86_64"
    _install_zip_binary(
        "https://github.com/denoland/deno/releases/latest/download/"
        f"deno-{machine}-apple-darwin.zip",
        "deno",
    )
    return "Deno installé dans ~/.local/bin."


def install_claude() -> str:
    _run_script("https://claude.ai/install.sh", shell="bash")
    return "Claude Code installé."


INSTALLERS: dict[str, Installer] = {
    "uv": install_uv,
    "node": install_node,
    "git": install_git,
    "ffmpeg": install_ffmpeg,
    "yt-dlp": install_ytdlp,
    "deno": install_deno,
    "claude": install_claude,
}


def install(tool_id: str) -> str:
    installer = INSTALLERS.get(tool_id)
    if installer is None:
        raise InstallError(f"Outil inconnu : {tool_id}")
    try:
        return installer()
    except InstallError:
        raise
    except (httpx.HTTPError, OSError, StopIteration, ValueError) as error:
        raise InstallError(f"Installation impossible : {error}") from error
