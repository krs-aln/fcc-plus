"""Cache des réponses sur disque, plafonné en taille."""

import asyncio
import json
import os
import time
from pathlib import Path

import pytest
from starlette.responses import JSONResponse, StreamingResponse

from free_claude_code.api.plus_cache import cached_http_response
from free_claude_code.api.response_streams import ManagedStreamingResponse
from free_claude_code.core.json_types import JsonObject, JsonValue
from free_claude_code.plus.cache import CACHE_HEADER, ResponseCache, cache_key
from free_claude_code.plus.config import CacheConfig
from tests.wire_payload import decode_object

SSE_OK = ["event: message_start\ndata: {}\n\n", "event: message_stop\ndata: {}\n\n"]


def test_key_ignores_field_order_and_metadata() -> None:
    empty: list[JsonValue] = []
    a: JsonObject = {"model": "m", "messages": empty, "metadata": {"user_id": "s1"}}
    b: JsonObject = {"messages": empty, "model": "m", "metadata": {"user_id": "s2"}}
    assert cache_key(a) == cache_key(b)
    assert cache_key(a) != cache_key({**a, "model": "autre"})


async def _consume(response: StreamingResponse) -> str:
    parts = [
        chunk if isinstance(chunk, str) else bytes(chunk).decode()
        async for chunk in response.body_iterator
    ]
    return "".join(parts)


async def _stream(chunks: list[str]):
    for chunk in chunks:
        yield chunk


@pytest.mark.asyncio
async def test_complete_stream_is_stored_and_replayed(tmp_path: Path) -> None:
    cache = ResponseCache(CacheConfig(), tmp_path)
    response = ManagedStreamingResponse(_stream(SSE_OK), media_type="text/event-stream")
    captured = cache.capture("k" * 64, response)
    assert isinstance(captured, StreamingResponse)
    assert await _consume(captured) == "".join(SSE_OK)
    await asyncio.sleep(0.05)
    found = cache.lookup("k" * 64)
    assert found is not None and found.stream_chunks == tuple(SSE_OK)
    hit = cached_http_response(found)
    assert isinstance(hit, StreamingResponse)
    assert hit.headers[CACHE_HEADER] == "hit"
    assert await _consume(hit) == "".join(SSE_OK)


@pytest.mark.asyncio
async def test_stream_with_error_is_not_stored(tmp_path: Path) -> None:
    cache = ResponseCache(CacheConfig(), tmp_path)
    chunks = [SSE_OK[0], "event: error\ndata: {}\n\n", SSE_OK[1]]
    response = ManagedStreamingResponse(_stream(chunks), media_type="text/event-stream")
    captured = cache.capture("e" * 64, response)
    assert isinstance(captured, StreamingResponse)
    await _consume(captured)
    await asyncio.sleep(0.05)
    assert cache.lookup("e" * 64) is None


def test_json_responses_and_errors(tmp_path: Path) -> None:
    cache = ResponseCache(CacheConfig(), tmp_path)
    cache.capture("a" * 64, JSONResponse({"ok": True}))
    cache.capture("b" * 64, JSONResponse({"error": 1}, status_code=429))
    found = cache.lookup("a" * 64)
    assert found is not None and found.json_body == '{"ok":true}'
    assert cached_http_response(found).body == b'{"ok":true}'
    assert cache.lookup("b" * 64) is None


def test_expired_entries_are_removed(tmp_path: Path) -> None:
    cache = ResponseCache(CacheConfig(duree_minutes=1), tmp_path)
    cache.capture("c" * 64, JSONResponse({"ok": True}))
    path = tmp_path / "cc" / f"{'c' * 64}.json"
    entry = decode_object(path.read_text())
    entry["created"] = time.time() - 120
    path.write_text(json.dumps(entry))
    assert cache.lookup("c" * 64) is None
    assert not path.exists()


def test_disk_limit_removes_oldest_first(tmp_path: Path) -> None:
    cache = ResponseCache(CacheConfig(taille_max_mo=1), tmp_path)
    big = "x" * 400_000
    for index, key in enumerate(("1" * 64, "2" * 64, "3" * 64)):
        cache.capture(key, JSONResponse({"data": big}))
        path = tmp_path / key[:2] / f"{key}.json"
        os.utime(path, (1_000 + index, 1_000 + index))
    cache.capture("4" * 64, JSONResponse({"data": big}))
    remaining = sorted(path.stem[0] for path in tmp_path.glob("*/*.json"))
    assert remaining == ["3", "4"]
    total = sum(path.stat().st_size for path in tmp_path.glob("*/*.json"))
    assert total <= 1024 * 1024
