"""FCC+ de bout en bout, à travers la vraie route /v1/messages."""

import asyncio
from collections.abc import AsyncIterator, Mapping
from typing import override
from unittest.mock import patch

import httpx
import pytest

from free_claude_code.application.model_metadata import ProviderModelInfo
from free_claude_code.config.custom_providers import CustomProviderDefinition
from free_claude_code.config.settings import Settings
from free_claude_code.core.anthropic import MessagesRequest
from free_claude_code.core.failures import ExecutionFailure, FailureKind
from free_claude_code.core.reasoning import ReasoningPolicy
from free_claude_code.core.stream_output import StreamOutput
from free_claude_code.core.stream_recovery import ContinuationSeed
from free_claude_code.plus.config import plus_config_path
from tests.api.model_fallback_support import (
    ControlledFallbackProvider,
    fallback_client,
)
from tests.api.support import create_test_app

FAKE_SECRET = "nvapi-FAKEtestSECRETabcdefghijklmnop0123456789"
PNG = {
    "type": "image",
    "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KGgo="},
}
CONFIG = """
[roles]
vision = ["nvidia_nim/vision-a", "groq/vision-b"]
code = ["nvidia_nim/coder", "groq/coder-backup"]

[[regles]]
role = "code"
niveaux = ["sonnet"]

[cache]
actif = false
"""


def _write_config(text: str = CONFIG) -> None:
    path = plus_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _payload(content: object, *, stream: bool = True) -> dict[str, object]:
    return {
        "model": "claude-sonnet-4-5",
        "max_tokens": 32,
        "stream": stream,
        "messages": [{"role": "user", "content": content}],
    }


def _rate_limited() -> ExecutionFailure:
    return ExecutionFailure(
        kind=FailureKind.RATE_LIMIT,
        status_code=429,
        message="Too many requests",
        retryable=True,
    )


SETTINGS = Settings(model="nvidia_nim/default-model")


def test_without_config_fcc_behaves_as_upstream() -> None:
    primary = ControlledFallbackProvider(text="ok")
    with fallback_client(
        primary, ControlledFallbackProvider(text="x"), settings=SETTINGS
    ) as client:
        response = client.post(
            "/v1/messages", json=_payload([{"type": "text", "text": "hi"}, PNG])
        )
    assert response.status_code == 200
    assert primary.stream_models == ["default-model"]


def test_png_is_routed_to_the_vision_model() -> None:
    _write_config()
    primary = ControlledFallbackProvider(text="Un chat sur un canape")
    with fallback_client(
        primary, ControlledFallbackProvider(text="x"), settings=SETTINGS
    ) as client:
        response = client.post(
            "/v1/messages", json=_payload([{"type": "text", "text": "Décris"}, PNG])
        )
    assert response.status_code == 200
    assert primary.stream_models == ["vision-a"]
    assert "Un chat sur un canape" in response.text


def test_text_request_follows_task_rule() -> None:
    _write_config()
    primary = ControlledFallbackProvider(text="ok")
    with fallback_client(
        primary, ControlledFallbackProvider(text="x"), settings=SETTINGS
    ) as client:
        client.post("/v1/messages", json=_payload("corrige ce bug"))
    assert primary.stream_models == ["coder"]


def test_rate_limited_model_falls_back_without_blocking_the_session() -> None:
    _write_config()
    primary = ControlledFallbackProvider(failure=_rate_limited())
    backup = ControlledFallbackProvider(text="reponse du secours")
    with fallback_client(primary, backup, settings=SETTINGS) as client:
        response = client.post("/v1/messages", json=_payload([PNG]))
    assert response.status_code == 200
    assert "reponse du secours" in response.text
    assert primary.stream_models == ["vision-a"]
    assert backup.stream_models == ["vision-b"]


def test_fake_secret_never_reaches_the_provider() -> None:
    _write_config()
    primary = ControlledFallbackProvider(text="ok")
    content = [
        {"type": "text", "text": f"Voici mon .env :\nNVIDIA_API_KEY={FAKE_SECRET}"},
    ]
    with fallback_client(
        primary, ControlledFallbackProvider(text="x"), settings=SETTINGS
    ) as client:
        response = client.post("/v1/messages", json=_payload(content))
    assert response.status_code == 200
    sent = primary.requests[0].model_dump_json()
    assert FAKE_SECRET not in sent
    assert "SECRET MASQUÉ PAR FCC+" in sent


def test_block_mode_answers_in_french_and_sends_nothing() -> None:
    _write_config(CONFIG + '\n[anti_secrets]\nmode = "bloquer"\n')
    primary = ControlledFallbackProvider(text="ok")
    with fallback_client(
        primary, ControlledFallbackProvider(text="x"), settings=SETTINGS
    ) as client:
        response = client.post("/v1/messages", json=_payload(f"clé {FAKE_SECRET}"))
    assert response.status_code == 400
    assert "FCC+ a bloqué l'envoi" in response.text
    assert FAKE_SECRET not in response.text
    assert primary.stream_models == []


def test_identical_request_is_served_from_cache() -> None:
    _write_config(CONFIG.replace("[cache]\nactif = false", "[cache]\nactif = true"))
    primary = ControlledFallbackProvider(text="reponse memorisee")
    with fallback_client(
        primary, ControlledFallbackProvider(text="x"), settings=SETTINGS
    ) as client:
        first = client.post("/v1/messages", json=_payload("même question"))
        second = client.post("/v1/messages", json=_payload("même question"))
        other = client.post("/v1/messages", json=_payload("autre question"))
    assert first.status_code == second.status_code == other.status_code == 200
    assert "reponse memorisee" in second.text
    assert second.headers.get("x-fccplus-cache") == "hit"
    assert len(primary.stream_models) == 2


class _SlowProvider(ControlledFallbackProvider):
    def __init__(self) -> None:
        super().__init__(text="ok")
        self.running = 0
        self.peak = 0

    @override
    async def stream_messages(
        self,
        request: MessagesRequest,
        input_tokens: int = 0,
        *,
        request_id: str | None = None,
        response_model: str | None = None,
        reasoning: ReasoningPolicy,
        request_headers: Mapping[str, str] | None = None,
        model_info: ProviderModelInfo | None = None,
        continuation: ContinuationSeed | None = None,
    ) -> AsyncIterator[StreamOutput]:
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await asyncio.sleep(0.05)
            async for chunk in super().stream_messages(
                request,
                input_tokens,
                request_id=request_id,
                response_model=response_model,
                reasoning=reasoning,
                request_headers=request_headers,
                model_info=model_info,
                continuation=continuation,
            ):
                yield chunk
        finally:
            self.running -= 1


@pytest.mark.asyncio
async def test_three_parallel_agents_share_the_queue() -> None:
    _write_config(CONFIG + "\n[file_attente]\nmax_simultanees = 1\n")
    provider = _SlowProvider()
    app = create_test_app(SETTINGS)

    def resolve(
        provider_id: str, api_key_number: int, *, lease: object
    ) -> _SlowProvider:
        del provider_id, api_key_number, lease
        return provider

    with patch("free_claude_code.api.routes.resolve_provider", side_effect=resolve):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            responses = await asyncio.gather(
                *(
                    client.post(
                        "/v1/messages", json=_payload(f"tâche {n}", stream=False)
                    )
                    for n in range(3)
                )
            )
    assert [response.status_code for response in responses] == [200, 200, 200]
    assert provider.peak == 1


def test_freellmapi_custom_provider_takes_over_after_nvidia_429() -> None:
    freellmapi_id = "custom_" + "f" * 32
    settings = Settings(
        model="nvidia_nim/default-model",
        custom_providers=(
            CustomProviderDefinition(
                provider_id=freellmapi_id,
                display_name="FreeLLMAPI",
                base_url="http://127.0.0.1:3001/v1",
            ),
        ),
    )
    _write_config(
        '[roles]\ncode = ["nvidia_nim/coder", "freellmapi/auto"]\n\n'
        '[[regles]]\nrole = "code"\n\n[cache]\nactif = false\n'
    )
    nvidia = ControlledFallbackProvider(failure=_rate_limited())
    freellmapi = ControlledFallbackProvider(text="reponse via FreeLLMAPI")
    with fallback_client(
        nvidia,
        ControlledFallbackProvider(text="x"),
        settings=settings,
        extra_providers={freellmapi_id: freellmapi},
    ) as client:
        response = client.post("/v1/messages", json=_payload("ajoute un test"))
    assert response.status_code == 200
    assert "reponse via FreeLLMAPI" in response.text
    assert nvidia.stream_models == ["coder"]
    assert freellmapi.stream_models == ["auto"]
