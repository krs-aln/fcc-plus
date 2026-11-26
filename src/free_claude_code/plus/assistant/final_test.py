"""Étape 9 : test final — texte et image à travers FCC+, courte vidéo si Groq/Gemini.

Le texte et l'image passent par FCC (donc par le routage, le filtre et la
file de FCC+), exactement comme une requête de Claude Code. La vidéo de test
est fabriquée sur place (mire FFmpeg + voix de synthèse macOS) puis envoyée à
Groq (transcription de la voix) et/ou Gemini (description de la vidéo).
"""

import base64
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

import httpx

from ..json_access import arr, field, response_json, text
from .providers import test_png
from .results import CheckLine, CheckResult
from .tools import find

SPOKEN_TEXT = "Bonjour, ceci est le test vidéo de FCC plus."

type Poster = Callable[..., httpx.Response]
type Getter = Callable[..., httpx.Response]


def _ask_fcc(
    post: Poster, base_url: str, token: str, content: object
) -> tuple[bool, str]:
    try:
        response = post(
            f"{base_url}/v1/messages",
            headers={"x-api-key": token, "anthropic-version": "2023-06-01"},
            json={
                "model": "claude-sonnet-4-5",
                "max_tokens": 400,
                "messages": [{"role": "user", "content": content}],
            },
            timeout=300,
        )
    except httpx.HTTPError as error:
        return False, f"FCC ne répond pas ({type(error).__name__})"
    if response.status_code != 200:
        return False, f"erreur {response.status_code} : {response.text[:160]}"
    blocks = arr(field(response_json(response), "content"))
    answer = " ".join(
        text(field(b, "text")) for b in blocks if field(b, "type") == "text"
    ).strip()
    return bool(answer), answer[:200] or "réponse vide"


def make_test_video(folder: Path) -> Path:
    ffmpeg, say = find("ffmpeg"), find("say")
    if ffmpeg is None or say is None:
        raise RuntimeError("FFmpeg est nécessaire pour fabriquer la vidéo de test.")
    voice = folder / "voix.aiff"
    video = folder / "test.mp4"
    subprocess.run([say, "-v", "Thomas", "-o", str(voice), SPOKEN_TEXT], check=False)
    if not voice.exists():
        subprocess.run([say, "-o", str(voice), SPOKEN_TEXT], check=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=10",
            "-i",
            str(voice),
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(video),
        ],
        check=True,
        timeout=120,
    )
    return video


def _groq_transcribe(
    video: Path, key: str, get: Getter, post: Poster
) -> tuple[bool, str]:
    listing = get(
        "https://api.groq.com/openai/v1/models",
        headers={"Authorization": f"Bearer {key}"},
        timeout=30,
    )
    ids = [text(field(m, "id")) for m in arr(field(response_json(listing), "data"))]
    model = next((i for i in ids if "whisper" in i), "whisper-large-v3-turbo")
    response = post(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {key}"},
        data={"model": model, "language": "fr"},
        files={"file": (video.name, video.read_bytes(), "video/mp4")},
        timeout=120,
    )
    if response.status_code != 200:
        return False, f"Groq : erreur {response.status_code}"
    return True, text(field(response_json(response), "text")).strip()[:200]


# Modèles essayés dans l'ordre (alias entretenus par Google d'abord), vérifiés
# gratuits le 26/11/2026. Les modèles « omni » n'ont pas de quota gratuit.
GEMINI_ORDER = (
    "models/gemini-flash-latest",
    "models/gemini-flash-lite-latest",
    "models/gemini-3-flash-preview",
    "models/gemini-3.1-flash-lite",
)
# Réponses qui veulent dire « essaie un autre modèle » : retiré (404),
# surchargé (503) ou pas de quota gratuit (429).
_GEMINI_TRY_NEXT = (404, 429, 503)
GEMINI_TIMEOUT = 90


def gemini_candidates(names: list[str]) -> list[str]:
    """Les modèles de ``GEMINI_ORDER`` que le compte propose, dans cet ordre."""
    available = set(names)
    return [name for name in GEMINI_ORDER if name in available]


def _gemini_describe(
    video: Path, key: str, get: Getter, post: Poster
) -> tuple[bool, str]:
    headers = {"x-goog-api-key": key}
    listing = get(
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
        headers=headers,
        timeout=30,
    )
    names = [
        text(field(m, "name"))
        for m in arr(field(response_json(listing), "models"))
        if "generateContent" in arr(field(m, "supportedGenerationMethods"))
    ]
    candidates = gemini_candidates(names)
    if not candidates:
        return False, "Gemini : aucun modèle « flash » disponible"
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "inline_data": {
                            "mime_type": "video/mp4",
                            "data": base64.b64encode(video.read_bytes()).decode(),
                        }
                    },
                    {"text": "Décris cette vidéo et ce qui y est dit, en une phrase."},
                ]
            }
        ]
    }
    status = 0
    for model in candidates:
        try:
            response = post(
                f"https://generativelanguage.googleapis.com/v1beta/{model}:generateContent",
                headers=headers,
                json=payload,
                timeout=GEMINI_TIMEOUT,
            )
        except httpx.HTTPError:
            status = 504
            continue
        status = response.status_code
        if status == 200:
            parts = arr(
                field(response_json(response), "candidates", 0, "content", "parts")
            )
            answer = " ".join(text(field(p, "text")) for p in parts).strip()[:200]
            return True, f"{answer} ({model.removeprefix('models/')})"
        if status not in _GEMINI_TRY_NEXT:
            break
    if status in (503, 504):
        return False, "Gemini : modèles surchargés en ce moment, réessaie plus tard"
    return False, f"Gemini : erreur {status}"


def run_final_test(
    *,
    fcc_url: str,
    token: str,
    groq_key: str | None,
    gemini_key: str | None,
    post: Poster = httpx.post,
    get: Getter = httpx.get,
    video_maker: Callable[[Path], Path] = make_test_video,
) -> CheckResult:
    lines: list[CheckLine] = []
    ok, text = _ask_fcc(
        post,
        fcc_url,
        token,
        "Réponds en une phrase : quelle est la capitale de la France ?",
    )
    lines.append(CheckLine("Texte", ok, text))
    image = base64.b64encode(test_png()).decode()
    ok, text = _ask_fcc(
        post,
        fcc_url,
        token,
        [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/png", "data": image},
            },
            {
                "type": "text",
                "text": "De quelle couleur est le carré ? Réponds en un mot.",
            },
        ],
    )
    lines.append(CheckLine("Image PNG", ok, text))
    if groq_key or gemini_key:
        with tempfile.TemporaryDirectory(prefix="fccplus-") as folder:
            try:
                video = video_maker(Path(folder))
            except (RuntimeError, OSError, subprocess.SubprocessError) as error:
                lines.append(CheckLine("Vidéo", False, str(error)))
            else:
                results: list[tuple[str, bool, str]] = []
                if groq_key:
                    results.append(
                        ("Groq", *_groq_transcribe(video, groq_key, get, post))
                    )
                if gemini_key:
                    results.append(
                        ("Gemini", *_gemini_describe(video, gemini_key, get, post))
                    )
                ok = any(result[1] for result in results)
                detail = " | ".join(f"{name} : {text}" for name, _ok, text in results)
                lines.append(CheckLine("Courte vidéo", ok, detail))
    all_ok = all(line.ok for line in lines)
    return CheckResult(
        all_ok,
        "Tout fonctionne : FCC+ est prêt."
        if all_ok
        else "Une partie du test a échoué.",
        tuple(lines),
    )
