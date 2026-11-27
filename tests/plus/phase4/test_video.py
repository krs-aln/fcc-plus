"""Phase 4c : analyse de vidéos (plugin Watch branché sur FCC+)."""

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from free_claude_code.plus import video
from free_claude_code.plus.installation import InstallationState
from free_claude_code.plus.keychain import GEMINI_KEY, GROQ_KEY, MemoryStore
from free_claude_code.plus.video_launcher import (
    Refusal,
    WatchSettings,
    environment,
    is_watch_script,
    load_settings,
    main,
    options,
    plan,
)

GROQ_VALUE = "valeur-groq-de-test"
GEMINI_VALUE = "valeur-gemini-de-test"


def keys(*names: str) -> MemoryStore:
    values = {GROQ_KEY: GROQ_VALUE, GEMINI_KEY: GEMINI_VALUE}
    return MemoryStore({name: values[name] for name in names})


def watch_tree(root: Path) -> Path:
    scripts = root / "cache" / "claude-video" / "watch" / "0.3.2" / "skills" / "watch"
    scripts = scripts / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "watch.py").write_text("print('watch')\n", encoding="utf-8")
    (scripts / "setup.py").write_text("print('setup')\n", encoding="utf-8")
    return scripts


def paths(tmp_path: Path) -> video.VideoPaths:
    return video.VideoPaths(
        home=tmp_path / "fccplus" / "video",
        watch_config=tmp_path / "config" / "watch" / ".env",
        plugins=tmp_path / "plugins",
    )


# ------------------------------------------------------------ lanceur


def test_economy_level_limits_frames_by_default() -> None:
    args = plan(
        "watch.py", ["https://exemple.test/v", "--question", "Q"], WatchSettings()
    )
    assert args[-2:] == ["--max-frames", "20"]


def test_frames_untouched_for_transcript_explicit_cap_or_gemini() -> None:
    settings = WatchSettings()
    assert plan("watch.py", ["u", "--detail", "transcript"], settings) == [
        "u",
        "--detail",
        "transcript",
    ]
    assert plan("watch.py", ["u", "--max-frames=5"], settings) == [
        "u",
        "--max-frames=5",
    ]
    gemini = WatchSettings(engine="gemini", keys=(GEMINI_KEY,))
    assert plan("watch.py", ["u"], gemini) == ["u"]
    assert plan("watch.py", ["u", "--engine", "local"], gemini)[-1] == "20"


@pytest.mark.parametrize(
    ("script", "args", "fragment"),
    [
        ("watch.py", ["u", "--whisper", "whisperx"], "WhisperX"),
        ("watch.py", ["u", "--whisper=openai"], "payante"),
        ("watch.py", ["u", "--whisper", "groq"], "Groq"),
        ("watch.py", ["u", "--engine", "gemini"], "Google"),
        ("watch.py", ["u", "--engine", "auto"], "Google"),
        ("watch.py", ["u", "--cookies-from-browser", "chrome"], "navigateur"),
        ("watch.py", ["u", "--cookies", "/tmp/autre.txt"], "cookies"),
        ("watch.py", ["u", "--detail", "token-burner"], "quota"),
        ("setup.py", ["--install-whisperx"], "WhisperX"),
        ("setup.py", ["--backend", "whisperx"], "WhisperX"),
        ("setup.py", ["--backend", "openai"], "payante"),
    ],
)
def test_refusals_explained_in_french(
    script: str, args: list[str], fragment: str
) -> None:
    with pytest.raises(Refusal, match=fragment):
        plan(script, args, WatchSettings())


def test_allowed_when_enabled(tmp_path: Path) -> None:
    jar = tmp_path / "cookies.txt"
    jar.write_text("# Netscape\n", encoding="utf-8")
    settings = WatchSettings(backend="groq", cookies=str(jar), keys=(GROQ_KEY,))
    args = ["u", "--whisper", "groq", "--cookies", str(jar)]
    assert plan("watch.py", args, settings)[:5] == args
    assert plan("frames.py", ["--whisper", "whisperx"], settings) == [
        "--whisper",
        "whisperx",
    ]


def test_options_parsing() -> None:
    assert options(["u", "--a", "1", "--b=2", "--flag", "--c", "-x"]) == {
        "--a": "1",
        "--b": "2",
        "--flag": "",
        "--c": "",
    }


def test_environment_only_passes_chosen_keys() -> None:
    base = {"PATH": "/bin", "GEMINI_API_KEY": "fuite", "OPENAI_API_KEY": "fuite"}
    settings = WatchSettings(backend="groq", keys=(GROQ_KEY,))
    env = environment(settings, base, {GROQ_KEY: GROQ_VALUE, GEMINI_KEY: GEMINI_VALUE})
    assert env["GROQ_API_KEY"] == GROQ_VALUE
    assert "GEMINI_API_KEY" not in env and "OPENAI_API_KEY" not in env
    assert env["WATCH_ENGINE"] == "local" and env["WATCH_WHISPER_BACKEND"] == "groq"
    assert env["WATCH_COOKIES_FROM_BROWSER"] == "" and env["PATH"] == "/bin"


def test_load_settings_is_cautious(tmp_path: Path) -> None:
    missing = load_settings(tmp_path / "absent.json")
    assert missing == WatchSettings()
    bad = tmp_path / "mauvais.json"
    bad.write_text("[1, 2]", encoding="utf-8")
    assert load_settings(bad) == WatchSettings()
    odd = tmp_path / "reglages.json"
    odd.write_text(
        json.dumps({"engine": "autre", "keys": ["GROQ_API_KEY", "AWS_SECRET"]}),
        encoding="utf-8",
    )
    loaded = load_settings(odd)
    assert loaded.engine == "local" and loaded.keys == (GROQ_KEY,)


def test_watch_script_must_live_in_plugins(tmp_path: Path) -> None:
    roots = [(tmp_path / "plugins").resolve()]
    scripts = watch_tree(tmp_path / "plugins")
    assert is_watch_script(scripts / "watch.py", roots)
    elsewhere = tmp_path / "projet" / "skills" / "watch" / "scripts"
    elsewhere.mkdir(parents=True)
    assert not is_watch_script(elsewhere / "watch.py", roots)
    sneaky = scripts / ".." / ".." / ".." / ".." / ".." / ".." / ".." / "x.py"
    assert not is_watch_script(sneaky, roots)


def test_main_passes_keys_only_to_watch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    scripts = watch_tree(tmp_path / "plugins")
    settings_file = tmp_path / "reglages.json"
    settings_file.write_text(
        json.dumps({"backend": "groq", "keys": [GROQ_KEY]}), encoding="utf-8"
    )
    calls: list[tuple[list[str], dict[str, str]]] = []
    asked: list[str] = []

    def run(_python: str, argv: list[str], env: dict[str, str]) -> None:
        calls.append((argv, env))

    def reader(name: str) -> str | None:
        asked.append(name)
        return GROQ_VALUE

    other = tmp_path / "projet" / "outil.py"
    assert main([str(other), "--x"], run=run, key_reader=reader) == 0
    assert calls[-1][0][1:] == [str(other), "--x"] and asked == []
    assert calls[-1][1].get("GROQ_API_KEY") != GROQ_VALUE

    code = main(
        [str(scripts / "watch.py"), "u"],
        run=run,
        key_reader=reader,
        settings_file=settings_file,
    )
    assert code == 0 and asked == [GROQ_KEY]
    argv, env = calls[-1]
    assert argv[1:] == [str(scripts / "watch.py"), "u", "--max-frames", "20"]
    assert env["GROQ_API_KEY"] == GROQ_VALUE

    before = len(calls)
    refused = main(
        [str(scripts / "watch.py"), "u", "--whisper", "whisperx"],
        run=run,
        key_reader=reader,
        settings_file=settings_file,
    )
    assert refused == 2 and len(calls) == before


# ------------------------------------------------------------ réglages FCC+


def test_effective_settings_need_choice_and_key() -> None:
    state = InstallationState()
    assert video.effective(state, keys())["backend"] == "none"
    assert video.effective(state, keys(GROQ_KEY))["keys"] == [GROQ_KEY]
    state.video_moteur = "gemini"
    assert video.effective(state, keys(GROQ_KEY))["engine"] == "local"
    both = video.effective(state, keys(GROQ_KEY, GEMINI_KEY))
    assert both["engine"] == "gemini" and both["keys"] == [GROQ_KEY, GEMINI_KEY]
    state.video_niveau = "transcription"
    assert video.effective(state, keys())["detail"] == "transcript"


def test_update_validates(tmp_path: Path) -> None:
    state = InstallationState()
    with pytest.raises(video.VideoError, match="Gemini"):
        video.update(state, {"moteur": "gemini"}, keys())
    with pytest.raises(video.VideoError, match="Groq"):
        video.update(state, {"transcription": "groq"}, keys())
    with pytest.raises(video.VideoError, match="inconnu"):
        video.update(state, {"niveau": "max"}, keys())
    with pytest.raises(video.VideoError, match="complet"):
        video.update(state, {"cookies": "cookies.txt"}, keys())
    with pytest.raises(video.VideoError, match="introuvable"):
        video.update(state, {"cookies": str(tmp_path / "absent.txt")}, keys())
    jar = tmp_path / "cookies.txt"
    jar.write_text("# Netscape\n", encoding="utf-8")
    video.update(
        state,
        {"moteur": "gemini", "niveau": "equilibre", "cookies": str(jar)},
        keys(GEMINI_KEY),
    )
    assert (state.video_moteur, state.video_niveau) == ("gemini", "equilibre")
    assert state.video_cookies == str(jar.resolve())
    video.update(state, {"cookies": ""}, keys())
    assert state.video_cookies == ""


def test_prepare_writes_files_without_secrets(tmp_path: Path) -> None:
    where = paths(tmp_path)
    where.watch_config.parent.mkdir(parents=True)
    where.watch_config.write_text(
        '# perso\nWATCH_ENGINE="gemini"\nWATCH_SUB_LANG="fr"\n', encoding="utf-8"
    )
    video.prepare(InstallationState(), keys(GROQ_KEY, GEMINI_KEY), where)

    shim = where.shim.read_text(encoding="utf-8")
    assert shim.startswith("#!/bin/sh") and "-I" in shim
    assert where.shim.stat().st_mode & stat.S_IXUSR
    settings = load_settings(where.settings)
    assert settings.engine == "local" and settings.keys == (GROQ_KEY,)
    config = where.watch_config.read_text(encoding="utf-8")
    assert "# perso" in config and 'WATCH_SUB_LANG="fr"' in config
    assert 'WATCH_ENGINE="local"' in config and 'SETUP_COMPLETE="true"' in config
    assert config.count("WATCH_ENGINE") == 1
    assert stat.S_IMODE(where.watch_config.stat().st_mode) == 0o600
    for written in (shim, config, where.settings.read_text(encoding="utf-8")):
        assert GROQ_VALUE not in written and GEMINI_VALUE not in written


def test_shim_runs_a_recent_python(tmp_path: Path) -> None:
    where = paths(tmp_path)
    video.prepare(InstallationState(), keys(), where, python=Path(sys.executable))
    result = subprocess.run(
        [str(where.shim), "-c", "import sys; print(sys.version_info >= (3, 10))"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "True"
    script = tmp_path / "projet.py"
    script.write_text("import sys; print('ok', sys.argv[1:])\n", encoding="utf-8")
    plain = subprocess.run(
        [str(where.shim), str(script), "a"],
        capture_output=True,
        text=True,
        check=True,
        env=dict(os.environ) | {"CLAUDE_CONFIG_DIR": str(tmp_path / "vide")},
    )
    assert plain.stdout.strip() == "ok ['a']"


def test_session_path_and_status(tmp_path: Path) -> None:
    where = paths(tmp_path)
    assert video.session_path("/bin", where) == "/bin"
    video.prepare(InstallationState(), keys(), where, python=Path(sys.executable))
    assert video.session_path("/bin", where) == f"{where.shim_dir}{os.pathsep}/bin"

    lines = video.status(InstallationState(), keys(), where)
    names = {str(line["nom"]): line for line in lines}
    assert names["Plugin Watch"]["ok"] is False
    assert names["Transcription"]["ok"] is False
    watch_tree(where.plugins)
    lines = video.status(InstallationState(), keys(GROQ_KEY), where)
    names = {str(line["nom"]): line for line in lines}
    assert names["Plugin Watch"]["ok"] is True
    assert "0.3.2" in str(names["Plugin Watch"]["detail"])
    assert names["Transcription"]["ok"] is True


def test_verify_without_plugin(tmp_path: Path) -> None:
    ok, message = video.verify(paths(tmp_path))
    assert not ok and "Plugins" in message
