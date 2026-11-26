"""Lecture du fichier ~/.fcc/fccplus.toml."""

import os
import tomllib
from pathlib import Path

from free_claude_code.plus.config import PlusConfig, load_plus_config, plus_config_path


def test_missing_file_disables_fccplus() -> None:
    assert load_plus_config() is None


def test_file_is_read_and_reloaded_when_changed() -> None:
    path = plus_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '[roles]\nvision = ["nvidia_nim/a"]\n\n[[regles]]\nrole = "code"\nniveaux = ["Sonnet"]\n',
        encoding="utf-8",
    )
    config = load_plus_config()
    assert config is not None
    assert config.roles["vision"] == ("nvidia_nim/a",)
    assert config.regles[0].niveaux == ("sonnet",)
    assert config.anti_secrets.mode == "masquer"

    path.write_text('[anti_secrets]\nmode = "bloquer"\n', encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    reloaded = load_plus_config()
    assert reloaded is not None and reloaded.anti_secrets.mode == "bloquer"


def test_invalid_file_disables_fccplus_without_crashing() -> None:
    path = plus_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[anti_secrets]\nmode = "peut-etre"\n', encoding="utf-8")
    assert load_plus_config() is None


def test_example_file_in_repository_is_valid() -> None:
    example = Path(__file__).resolve().parents[2] / "fccplus.exemple.toml"
    with example.open("rb") as handle:
        config = PlusConfig.model_validate(tomllib.load(handle))
    assert {"vision", "raisonnement", "code", "rapide"} <= set(config.roles)
