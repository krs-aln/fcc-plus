"""Cache des réponses sur disque.

Une requête strictement identique à une requête récente (même modèle, même
conversation, mêmes réglages) est servie depuis le disque sans consommer de
quota. Seules les réponses complètes et sans erreur sont gardées. La place
occupée est plafonnée : les réponses les plus anciennes sont supprimées.
"""

import asyncio
import hashlib
import json
import os
import time
from collections.abc import AsyncIterable, AsyncIterator, Iterable
from dataclasses import dataclass
from pathlib import Path

from loguru import logger
from starlette.responses import JSONResponse, Response, StreamingResponse

from free_claude_code.config import paths
from free_claude_code.core.json_types import JsonObject, JsonValue, load_json_value
from free_claude_code.core.trace import close_stream_input

from .config import CacheConfig

_FORMAT_VERSION = "fccplus-cache-1"
# Champs qui changent d'une session à l'autre sans changer la réponse attendue.
_IGNORED_FIELDS = frozenset({"metadata"})
SSE_MEDIA_TYPE = "text/event-stream"
CACHE_HEADER = "x-fccplus-cache"


@dataclass(frozen=True, slots=True)
class CachedResponse:
    """Réponse retrouvée : un flux SSE rejoué, ou un corps JSON."""

    stream_chunks: tuple[str, ...] | None
    json_body: str | None


def cache_dir() -> Path:
    return paths.config_dir_path() / "cache" / "reponses"


def cache_key(body: JsonObject) -> str:
    """Empreinte stable de la requête (indépendante de l'ordre des champs)."""
    relevant = {key: value for key, value in body.items() if key not in _IGNORED_FIELDS}
    payload = json.dumps(
        [_FORMAT_VERSION, relevant],
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ResponseCache:
    def __init__(self, config: CacheConfig, root: Path | None = None) -> None:
        self._config = config
        self._root = root or cache_dir()

    def _path(self, key: str) -> Path:
        return self._root / key[:2] / f"{key}.json"

    def lookup(self, key: str) -> CachedResponse | None:
        """Réponse enregistrée encore valide, ou ``None``."""
        path = self._path(key)
        try:
            entry = load_json_value(path.read_bytes())
        except FileNotFoundError:
            return None
        except OSError, ValueError:
            path.unlink(missing_ok=True)
            return None
        if not isinstance(entry, dict) or _expired(entry, self._config):
            path.unlink(missing_ok=True)
            return None
        chunks = entry.get("chunks")
        if entry.get("kind") == "sse" and isinstance(chunks, list):
            texts = tuple(chunk for chunk in chunks if isinstance(chunk, str))
            return CachedResponse(stream_chunks=texts, json_body=None)
        body = entry.get("body")
        if entry.get("kind") == "json" and isinstance(body, str):
            return CachedResponse(stream_chunks=None, json_body=body)
        path.unlink(missing_ok=True)
        return None

    def capture(self, key: str, response: object) -> object:
        """Enregistre ``response`` quand elle se termine correctement."""
        if getattr(response, "status_code", None) != 200:
            return response
        if isinstance(response, StreamingResponse):
            if not (response.media_type or "").startswith(SSE_MEDIA_TYPE):
                return response
            response.body_iterator = self._tee(key, response.body_iterator)
            return response
        if isinstance(response, JSONResponse | Response):
            body = bytes(response.body).decode("utf-8", errors="replace")
            self._store(key, {"kind": "json", "body": body})
        return response

    async def _tee(
        self, key: str, source: AsyncIterable[str | bytes | memoryview]
    ) -> AsyncIterator[str | bytes | memoryview]:
        chunks: list[str] = []
        complete = False
        try:
            async for chunk in source:
                chunks.append(
                    chunk
                    if isinstance(chunk, str)
                    else bytes(chunk).decode("utf-8", errors="replace")
                )
                yield chunk
            complete = True
        finally:
            await close_stream_input(
                source, owner="fccplus_cache", source="api", preserved_error=None
            )
        text = "".join(chunks)
        if complete and "message_stop" in text and "event: error" not in text:
            await asyncio.to_thread(self._store, key, {"kind": "sse", "chunks": chunks})

    def _store(self, key: str, entry: dict[str, JsonValue]) -> None:
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({**entry, "created": time.time()}, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(temporary, path)
            self.enforce_limit()
        except OSError as error:
            logger.warning("FCC+ : réponse non mise en cache ({})", error)

    def enforce_limit(self) -> None:
        """Supprime les plus anciennes réponses au-delà du plafond de taille."""
        limit = self._config.taille_max_mo * 1024 * 1024
        files = sorted(_entries(self._root.glob("*/*.json")), key=lambda f: f[1])
        total = sum(size for _path, _mtime, size in files)
        for path, _mtime, size in files:
            if total <= limit:
                break
            path.unlink(missing_ok=True)
            total -= size


def _expired(entry: dict[str, JsonValue], config: CacheConfig) -> bool:
    created = entry.get("created")
    if not isinstance(created, int | float):
        return True
    return time.time() - created > config.duree_minutes * 60


def _entries(candidates: Iterable[Path]) -> list[tuple[Path, float, int]]:
    found: list[tuple[Path, float, int]] = []
    for path in candidates:
        try:
            stat = path.stat()
        except OSError:
            continue
        found.append((path, stat.st_mtime, stat.st_size))
    return found
