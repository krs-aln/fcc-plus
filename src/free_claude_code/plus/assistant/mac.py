"""Étape 1 : vérification du Mac (macOS, mémoire, disque, Internet)."""

import platform
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import httpx

from .results import CheckLine, CheckResult, from_lines

MIN_MACOS = (12, 0)
MIN_RAM_GB = 8
MIN_DISK_GB = 5
INTERNET_PROBE = "https://integrate.api.nvidia.com/v1/models"


def _macos_version() -> tuple[int, ...]:
    release = platform.mac_ver()[0]
    return tuple(int(part) for part in release.split(".") if part.isdigit())


def _ram_gb() -> float:
    output = subprocess.run(
        ["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=False
    ).stdout.strip()
    return int(output) / 1024**3 if output.isdigit() else 0.0


def _disk_free_gb() -> float:
    return shutil.disk_usage(Path.home()).free / 1024**3


def _internet() -> bool:
    try:
        return httpx.get(INTERNET_PROBE, timeout=10).status_code < 500
    except httpx.HTTPError:
        return False


def check_mac(
    *,
    macos: Callable[[], tuple[int, ...]] = _macos_version,
    ram_gb: Callable[[], float] = _ram_gb,
    disk_gb: Callable[[], float] = _disk_free_gb,
    internet: Callable[[], bool] = _internet,
    machine: Callable[[], str] = platform.machine,
) -> CheckResult:
    version = macos()
    ram = ram_gb()
    disk = disk_gb()
    arch = machine()
    lines = [
        CheckLine(
            "macOS",
            bool(version) and version >= MIN_MACOS,
            f"version {'.'.join(map(str, version)) or 'inconnue'}"
            f" (minimum {MIN_MACOS[0]})",
        ),
        CheckLine(
            "Mémoire",
            ram >= MIN_RAM_GB,
            f"{ram:.0f} Go (minimum {MIN_RAM_GB} Go)",
        ),
        CheckLine(
            "Espace disque libre",
            disk >= MIN_DISK_GB,
            f"{disk:.0f} Go (minimum {MIN_DISK_GB} Go)",
        ),
        CheckLine("Connexion Internet", internet(), "accès à build.nvidia.com"),
        CheckLine(
            "Processeur",
            True,
            "Apple Silicon"
            if arch == "arm64"
            else "Intel (le Studio vidéo local "
            "ne sera pas disponible, Kaggle/Colab le remplaceront)",
        ),
    ]
    return from_lines(
        lines,
        "Ton Mac convient.",
        "Ton Mac ne remplit pas toutes les conditions : voir les lignes en rouge.",
    )
