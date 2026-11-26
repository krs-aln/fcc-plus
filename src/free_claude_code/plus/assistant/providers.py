"""Étapes 3, 5, 6, 7 : test réel des clés des fournisseurs.

Chaque clé est testée par un vrai appel, avant d'être rangée dans le
Trousseau. Les clés ne sont jamais écrites dans le journal.
"""

import base64
import io
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from ..json_access import field, response_json, text
from .results import CheckLine, CheckResult

NVIDIA_BASE = "https://integrate.api.nvidia.com/v1"
# Modèles essayés dans l'ordre : le premier qui répond suffit.
NVIDIA_TEXT_MODELS = (
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    "nvidia/nemotron-3-ultra-550b-a55b",
)
NVIDIA_VISION_MODELS = (
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
)

type Poster = Callable[..., httpx.Response]
type Getter = Callable[..., httpx.Response]


def test_png() -> bytes:
    """Petite image de test : un carré rouge sur fond blanc."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (96, 96), "white")
    ImageDraw.Draw(image).rectangle((24, 24, 72, 72), fill="red")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _chat(
    post: Poster, key: str, model: str, content: object, timeout: float = 120
) -> tuple[int, str]:
    response = post(
        f"{NVIDIA_BASE}/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": model,
            "max_tokens": 300,
            "messages": [{"role": "user", "content": content}],
        },
        timeout=timeout,
    )
    if response.status_code != 200:
        return response.status_code, ""
    message = field(response_json(response), "choices", 0, "message")
    return 200, text(field(message, "content")) or text(
        field(message, "reasoning_content")
    )


def _first_working(
    post: Poster, key: str, models: tuple[str, ...], content: object
) -> tuple[str | None, int]:
    last_status = 0
    for model in models:
        try:
            status, _text = _chat(post, key, model, content)
        except httpx.HTTPError:
            status = 0
        if status == 200:
            return model, 200
        last_status = status
        if status in (401, 403):
            break
    return None, last_status


def check_nvidia(key: str, *, post: Poster = httpx.post) -> CheckResult:
    key = key.strip()
    if not key.startswith("nvapi-"):
        return CheckResult(
            False,
            "Clé refusée : elle doit commencer par « nvapi- » et être copiée en entier.",
        )
    text_model, text_status = _first_working(
        post, key, NVIDIA_TEXT_MODELS, "Réponds juste : OK"
    )
    if text_status in (401, 403):
        return CheckResult(
            False,
            "Clé refusée par NVIDIA : vérifie qu'elle est copiée en entier et "
            "qu'elle n'a pas été supprimée sur build.nvidia.com.",
        )
    image = base64.b64encode(test_png()).decode()
    vision_model, _ = _first_working(
        post,
        key,
        NVIDIA_VISION_MODELS,
        [
            {"type": "text", "text": "De quelle couleur est le carré ?"},
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{image}"},
            },
        ],
    )
    lines = (
        CheckLine(
            "Modèle texte", text_model is not None, text_model or "aucun n'a répondu"
        ),
        CheckLine(
            "Modèle de vision",
            vision_model is not None,
            vision_model or "aucun n'a répondu",
        ),
    )
    ok = text_model is not None and vision_model is not None
    return CheckResult(
        ok,
        "Clé valide : le modèle texte et le modèle de vision ont répondu."
        if ok
        else "La clé est acceptée mais un modèle ne répond pas (surcharge NVIDIA ?). "
        "Réessaie dans une minute.",
        lines,
    )


@dataclass(frozen=True, slots=True)
class KeyProvider:
    id: str
    label: str
    env: str
    prefix: str
    test_url: str
    howto_url: str
    howto: str
    header: str = "Authorization"
    bearer: bool = True


GROQ = KeyProvider(
    "groq",
    "Groq",
    "GROQ_API_KEY",
    "gsk_",
    "https://api.groq.com/openai/v1/models",
    "https://console.groq.com/keys",
    "Crée un compte gratuit sur console.groq.com, puis « API Keys » → « Create API Key ».",
)
GEMINI = KeyProvider(
    "gemini",
    "Gemini",
    "GEMINI_API_KEY",
    "AIza",
    "https://generativelanguage.googleapis.com/v1beta/models",
    "https://aistudio.google.com/app/apikey",
    "Connecte-toi sur aistudio.google.com avec un compte Google, puis « Create API key ».",
    header="x-goog-api-key",
    bearer=False,
)
OTHER_PROVIDERS = (
    KeyProvider(
        "openrouter",
        "OpenRouter",
        "OPENROUTER_API_KEY",
        "sk-or-",
        "https://openrouter.ai/api/v1/key",
        "https://openrouter.ai/keys",
        "Modèles « :free » d'OpenRouter.",
    ),
    KeyProvider(
        "mistral",
        "Mistral",
        "MISTRAL_API_KEY",
        "",
        "https://api.mistral.ai/v1/models",
        "https://console.mistral.ai/api-keys",
        "Offre gratuite « Experiment » de La Plateforme.",
    ),
    KeyProvider(
        "cerebras",
        "Cerebras",
        "CEREBRAS_API_KEY",
        "csk-",
        "https://api.cerebras.ai/v1/models",
        "https://cloud.cerebras.ai",
        "Offre gratuite de Cerebras Cloud.",
    ),
    KeyProvider(
        "cohere",
        "Cohere",
        "COHERE_API_KEY",
        "",
        "https://api.cohere.com/v1/models",
        "https://dashboard.cohere.com/api-keys",
        "Clé d'essai gratuite de Cohere.",
    ),
)
KEY_PROVIDERS = {provider.id: provider for provider in (GROQ, GEMINI, *OTHER_PROVIDERS)}


def check_key(
    provider: KeyProvider, key: str, *, get: Getter = httpx.get
) -> CheckResult:
    key = key.strip()
    if not key:
        return CheckResult(False, "Colle d'abord ta clé.")
    # Le début habituel de la clé n'est qu'un indice : les fournisseurs changent
    # parfois de format. Seul le vrai appel de test décide.
    unusual = bool(provider.prefix) and not key.startswith(provider.prefix)
    value = f"Bearer {key}" if provider.bearer else key
    try:
        response = get(provider.test_url, headers={provider.header: value}, timeout=30)
    except httpx.HTTPError:
        return CheckResult(
            False, f"{provider.label} ne répond pas : vérifie ta connexion."
        )
    if response.status_code == 200:
        return CheckResult(
            True, f"Clé {provider.label} valide : l'appel de test a réussi."
        )
    if response.status_code in (400, 401, 403):
        hint = (
            f" D'habitude, une clé {provider.label} commence par « {provider.prefix} » :"
            " vérifie que tu as copié la bonne."
            if unusual
            else ""
        )
        return CheckResult(
            False,
            f"Clé refusée par {provider.label} : vérifie qu'elle est complète.{hint}",
        )
    return CheckResult(
        False,
        f"{provider.label} a répondu {response.status_code} : réessaie dans un moment.",
    )
