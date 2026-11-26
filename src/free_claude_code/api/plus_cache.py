"""FCC+ : transforme une réponse retrouvée dans le cache en réponse HTTP."""

from collections.abc import AsyncIterator

from starlette.responses import Response

from free_claude_code.plus.cache import CACHE_HEADER, SSE_MEDIA_TYPE, CachedResponse

from .response_streams import ManagedStreamingResponse


def cached_http_response(cached: CachedResponse) -> Response:
    headers = {CACHE_HEADER: "hit"}
    if cached.stream_chunks is not None:
        return ManagedStreamingResponse(
            _replay(cached.stream_chunks), media_type=SSE_MEDIA_TYPE, headers=headers
        )
    return Response(
        content=cached.json_body or "", media_type="application/json", headers=headers
    )


async def _replay(chunks: tuple[str, ...]) -> AsyncIterator[str]:
    for chunk in chunks:
        yield chunk
