"""Journal des décisions de routage FCC+ (une ligne JSON par requête).

FCC l'écrit (processus du proxy) ; l'interface le lit (processus ``fccplus``)
pour afficher le modèle de chaque agent et la jauge du quota. Aucun contenu
de conversation n'y figure : agent, rôle, modèle, nombre de secrets masqués.
"""

import json
import os
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from free_claude_code.config import paths
from free_claude_code.core.json_types import load_json_value

from .json_access import obj, text

MAX_BYTES = 2 * 1024 * 1024
_lock = threading.Lock()


def log_path() -> Path:
    return paths.config_dir_path() / "logs" / "fccplus-routage.jsonl"


@dataclass(frozen=True, slots=True)
class RouteRecord:
    time: float
    agent: str
    role: str
    model: str
    secrets: int


def record_route(agent: str, role: str, model: str, secrets: int) -> None:
    line = json.dumps(
        {
            "t": round(time.time(), 3),
            "agent": agent,
            "role": role,
            "model": model,
            "secrets": secrets,
        },
        ensure_ascii=False,
    )
    path = log_path()
    with _lock:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > MAX_BYTES:
                os.replace(path, path.with_suffix(".jsonl.1"))
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass


def _parse(lines: Iterable[str]) -> list[RouteRecord]:
    records: list[RouteRecord] = []
    for line in lines:
        try:
            data = obj(load_json_value(line))
        except ValueError:
            continue
        moment = data.get("t")
        secrets = data.get("secrets")
        if not isinstance(moment, int | float):
            continue
        records.append(
            RouteRecord(
                float(moment),
                text(data.get("agent")),
                text(data.get("role")),
                text(data.get("model")),
                secrets if isinstance(secrets, int) else 0,
            )
        )
    return records


def recent(seconds: float, now: float | None = None) -> list[RouteRecord]:
    """Décisions des ``seconds`` dernières secondes (lit seulement la fin du fichier)."""
    path = log_path()
    now = time.time() if now is None else now
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 256 * 1024))
            tail = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [r for r in _parse(tail) if now - r.time <= seconds]
