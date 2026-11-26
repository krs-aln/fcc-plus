"""Vérifications réelles des étapes (avec de faux services)."""

import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from free_claude_code.plus.assistant import freellmapi, profiles, providers, tools
from free_claude_code.plus.assistant.catalog import (
    catalog_alerts,
    export_configuration,
    weekly_check,
)
from free_claude_code.plus.assistant.final_test import run_final_test
from free_claude_code.plus.assistant.mac import check_mac
from free_claude_code.plus.config import PlusConfig, load_plus_config
from free_claude_code.plus.installation import InstallationState
from free_claude_code.plus.keychain import GROQ_KEY, NVIDIA_KEY, MemoryStore


def _response(status: int, payload: object = None) -> httpx.Response:
    return httpx.Response(
        status, json=payload, request=httpx.Request("GET", "https://x")
    )


def test_mac_check_reports_each_condition() -> None:
    ok = check_mac(
        macos=lambda: (14, 8),
        ram_gb=lambda: 16,
        disk_gb=lambda: 50,
        internet=lambda: True,
        machine=lambda: "x86_64",
    )
    assert ok.ok and "Intel" in ok.lines[-1].detail
    ko = check_mac(
        macos=lambda: (11, 7),
        ram_gb=lambda: 4,
        disk_gb=lambda: 2,
        internet=lambda: False,
        machine=lambda: "arm64",
    )
    assert not ko.ok
    assert [line.ok for line in ko.lines] == [False, False, False, False, True]


def test_tools_check_offers_install_for_missing_or_old(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    versions = {
        "uv": "0.13.9",
        "node": "18.20.8",
        "git": "2.39",
        "ffmpeg": None,
        "yt-dlp": "2026.11.1",
        "deno": "2.5",
        "claude": "2.1.3",
    }

    def version_of(binary: str, *args: str) -> str | None:
        del args
        return versions[binary]

    monkeypatch.setattr(tools, "version_of", version_of)
    result = tools.check_tools()
    lines = {line.label: line for line in result.lines}
    assert not result.ok
    assert lines["Node.js 20+"].action == "installer:node"
    assert "trop ancienne" in lines["Node.js 20+"].detail
    assert lines["FFmpeg"].action == "installer:ffmpeg"
    assert lines["Git"].ok and not lines["Git"].action


def test_search_path_keeps_user_order_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "/mon/node/bin:/usr/local/bin")
    parts = tools.search_path().split(":")
    assert parts[0] == "/mon/node/bin"
    assert parts.index("/usr/local/bin") == 1


def test_unknown_tool_install_is_refused() -> None:
    with pytest.raises(tools.InstallError):
        tools.install("inconnu")


class FakeNvidia:
    def __init__(self, statuses: dict[str, int]) -> None:
        self.statuses = statuses
        self.models: list[str] = []

    def __call__(
        self, url: str, *, json: dict[str, object], **_: object
    ) -> httpx.Response:
        model = str(json["model"])
        self.models.append(model)
        status = self.statuses.get(model, 404)
        body = {"choices": [{"message": {"content": "OK"}}]} if status == 200 else {}
        return _response(status, body)


def test_nvidia_key_needs_text_and_vision_models() -> None:
    all_ok = FakeNvidia(
        {providers.NVIDIA_TEXT_MODELS[0]: 200, providers.NVIDIA_VISION_MODELS[0]: 200}
    )
    result = providers.check_nvidia("nvapi-test", post=all_ok)
    assert result.ok and "modèle de vision" in result.message
    fallback = FakeNvidia(
        {providers.NVIDIA_TEXT_MODELS[1]: 200, providers.NVIDIA_VISION_MODELS[1]: 200}
    )
    assert providers.check_nvidia("nvapi-test", post=fallback).ok
    no_vision = FakeNvidia({providers.NVIDIA_TEXT_MODELS[0]: 200})
    assert not providers.check_nvidia("nvapi-test", post=no_vision).ok


def test_nvidia_key_refused_or_malformed() -> None:
    refused = FakeNvidia(dict.fromkeys(providers.NVIDIA_TEXT_MODELS, 401))
    result = providers.check_nvidia("nvapi-faux", post=refused)
    assert not result.ok and "refusée" in result.message
    assert refused.models == [providers.NVIDIA_TEXT_MODELS[0]]
    assert "nvapi-" in providers.check_nvidia("pas-une-cle").message


def test_simple_key_check_uses_provider_header() -> None:
    seen: dict[str, object] = {}

    def get(url: str, *, headers: dict[str, str], **_: object) -> httpx.Response:
        seen.update(url=url, headers=headers)
        return _response(200, {})

    assert providers.check_key(providers.GEMINI, "AIzaXYZ", get=get).ok
    assert seen["headers"] == {"x-goog-api-key": "AIzaXYZ"}
    # Un format inhabituel n'est pas refusé d'office : l'appel réel décide.
    assert providers.check_key(providers.GEMINI, "AQ.nouveau-format", get=get).ok

    def refuse(*args: object, **kwargs: object) -> httpx.Response:
        del args, kwargs
        return _response(401)

    refused = providers.check_key(providers.GROQ, "gsk_x", get=refuse)
    assert not refused.ok and "refusée" in refused.message
    odd = providers.check_key(providers.GROQ, "xai-autre", get=refuse)
    assert not odd.ok and "gsk_" in odd.message


def test_freellmapi_endpoint_and_unified_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def get_models(*args: object, **kwargs: object) -> httpx.Response:
        del args, kwargs
        return _response(200, {"data": [{"id": "auto"}]})

    monkeypatch.setattr(httpx, "get", get_models)
    assert freellmapi.check_endpoint("http://127.0.0.1:3001/v1", "freellmapi-abc").ok
    assert not freellmapi.check_endpoint("http://127.0.0.1:3001/v1", "autre").ok
    database = freellmapi.database_path(tmp_path)
    database.parent.mkdir(parents=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE settings (key TEXT, value TEXT)")
        connection.execute(
            "INSERT INTO settings VALUES ('unified_api_key', 'freellmapi-u')"
        )
    assert freellmapi.read_unified_key(tmp_path) == "freellmapi-u"
    assert freellmapi.read_unified_key(tmp_path / "vide") is None


@pytest.mark.parametrize("profile_id", sorted(profiles.PROFILES))
def test_profiles_render_valid_config(profile_id: str, tmp_path: Path) -> None:
    path = profiles.apply_profile(profile_id, tmp_path / "fccplus.toml")
    profiles.apply_profile(profile_id, path)
    assert (tmp_path / "fccplus.toml.bak").exists()
    assert "profil" in path.read_text()


def test_profile_is_loaded_by_fccplus() -> None:
    profiles.apply_profile("econome")
    config = load_plus_config()
    assert config is not None and config.file_attente.max_simultanees == 2


def test_project_dir_check(tmp_path: Path) -> None:
    missing = tmp_path / "Projets"
    result = profiles.check_project_dir(str(missing))
    assert not result.ok and result.lines[0].action == "creer_dossier"
    assert profiles.check_project_dir(str(missing), create=True).ok
    assert not profiles.check_project_dir("relatif/dossier").ok


def test_catalog_alerts_propose_replacement() -> None:
    config = PlusConfig(roles={"code": ("nvidia_nim/retire/modele", profiles.ULTRA)})
    catalog: set[str] = {
        profiles.ULTRA.removeprefix("nvidia_nim/"),
        profiles.MISTRAL.removeprefix("nvidia_nim/"),
    }
    alerts = catalog_alerts(config, catalog)
    assert len(alerts) == 1
    assert "retire/modele" in alerts[0] and "mistral-large" in alerts[0]


def test_weekly_check_runs_once_a_week() -> None:
    config = PlusConfig(roles={"code": ("nvidia_nim/x",)})
    state = InstallationState()
    calls: list[int] = []

    def fetch() -> set[str]:
        calls.append(1)
        return {"x"}

    assert weekly_check(state, config, fetch, now=1_000_000)
    assert not weekly_check(state, config, fetch, now=1_000_000 + 3600)
    assert weekly_check(state, config, fetch, now=1_000_000 + 8 * 24 * 3600)
    assert len(calls) == 2 and state.alertes_catalogue == []


def test_export_contains_no_secret() -> None:
    store = MemoryStore({NVIDIA_KEY: "nvapi-TRES-SECRET", GROQ_KEY: "gsk_SECRET"})
    exported = export_configuration(
        InstallationState(profil="equilibre"), store, (NVIDIA_KEY, GROQ_KEY)
    )
    assert "SECRET" not in exported
    assert NVIDIA_KEY in exported and "equilibre" in exported


def test_final_test_text_image_and_video(tmp_path: Path) -> None:
    def post(url: str, **kwargs: object) -> httpx.Response:
        if url.endswith("/v1/messages"):
            return _response(
                200, {"content": [{"type": "text", "text": "Paris / rouge"}]}
            )
        return _response(200, {"text": SPOKEN})

    def get(url: str, **_: object) -> httpx.Response:
        return _response(200, {"data": [{"id": "whisper-large-v3-turbo"}]})

    SPOKEN = "Bonjour, ceci est le test vidéo"
    result = run_final_test(
        fcc_url="http://127.0.0.1:8082",
        token="t",
        groq_key="gsk_x",
        gemini_key=None,
        post=post,
        get=get,
        video_maker=_fake_video,
    )
    assert result.ok
    assert [line.label for line in result.lines] == [
        "Texte",
        "Image PNG",
        "Courte vidéo",
    ]
    without_video = run_final_test(
        fcc_url="http://x",
        token="t",
        groq_key=None,
        gemini_key=None,
        post=post,
        get=get,
    )
    assert [line.label for line in without_video.lines] == ["Texte", "Image PNG"]


def _fake_video(folder: Path) -> Path:
    path = folder / "test.mp4"
    path.write_bytes(b"mp4")
    return path


def test_ffmpeg_url_comes_from_evermeet_info_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def get(url: str, **kwargs: object) -> httpx.Response:
        del kwargs
        assert url == "https://evermeet.cx/ffmpeg/info/ffprobe/release"
        return _response(
            200,
            {
                "download": {
                    "zip": {
                        "url": "https://evermeet.cx/ffmpeg/ffprobe-9.1.zip",
                        "size": 42,
                    }
                }
            },
        )

    monkeypatch.setattr(httpx, "get", get)
    assert tools._evermeet_zip("ffprobe") == (
        "https://evermeet.cx/ffmpeg/ffprobe-9.1.zip",
        42,
    )


def test_zip_binary_is_written_atomically_and_linked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("ffmpeg", b"#!/bin/sh\necho ok\n")
    archive = buffer.getvalue()
    monkeypatch.setattr(tools, "plus_home", lambda: tmp_path / "plus")
    monkeypatch.setattr(tools, "user_bin", lambda: tmp_path / "bin")

    def download(url: str, timeout: float = 600) -> bytes:
        del url, timeout
        return archive

    monkeypatch.setattr(tools, "_download", download)
    with pytest.raises(tools.InstallError, match="incomplet"):
        tools._install_zip_binary("https://x", "ffmpeg", expected_size=1)
    path = tools._install_zip_binary("https://x", "ffmpeg", expected_size=len(archive))
    tools._install_zip_binary("https://x", "ffmpeg", expected_size=len(archive))
    link = tmp_path / "bin" / "ffmpeg"
    assert link.is_symlink() and link.resolve() == path.resolve()
    assert not list((tmp_path / "plus" / "bin").glob(".*.tmp"))


def test_gemini_candidates_order_and_fallback() -> None:
    from free_claude_code.plus.assistant.final_test import (
        _gemini_describe,
        gemini_candidates,
    )

    names = [
        "models/gemini-2.5-flash-preview-tts",
        "models/gemini-omni-1.2-flash",
        "models/gemini-flash-latest",
        "models/gemini-3-flash-preview",
        "models/gemini-flash-lite-latest",
    ]
    assert gemini_candidates(names) == [
        "models/gemini-flash-latest",
        "models/gemini-flash-lite-latest",
        "models/gemini-3-flash-preview",
    ]
    statuses = {
        "models/gemini-flash-latest": 503,
        "models/gemini-flash-lite-latest": 429,
        "models/gemini-3-flash-preview": 200,
    }

    def get(url: str, **kwargs: object) -> httpx.Response:
        del url, kwargs
        return _response(
            200,
            {
                "models": [
                    {"name": n, "supportedGenerationMethods": ["generateContent"]}
                    for n in names
                ]
            },
        )

    def post(url: str, **kwargs: object) -> httpx.Response:
        del kwargs
        model = url.split("/v1beta/")[1].split(":")[0]
        status = statuses[model]
        body = {"candidates": [{"content": {"parts": [{"text": "Une mire"}]}}]}
        return _response(status, body if status == 200 else {})

    video = Path(__file__)
    ok, message = _gemini_describe(video, "k", get, post)
    assert ok and "gemini-3-flash-preview" in message
