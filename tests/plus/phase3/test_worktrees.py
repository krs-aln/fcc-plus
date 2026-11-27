"""Copies séparées des agents : liste, aperçu, fusion (et conflit), abandon."""

import subprocess
from pathlib import Path

import pytest

from free_claude_code.plus.app import worktrees
from free_claude_code.plus.json_access import field

ID = ["-c", "user.name=t", "-c", "user.email=t@t.invalid"]


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *ID, *args], check=True, capture_output=True)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    (tmp_path / "calc.py").write_text("def additionner(a, b):\n    return a + b\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "départ")
    return tmp_path


def _agent_copy(project: Path, name: str, content: str, *, commit: bool = True) -> Path:
    path = project / ".claude" / "worktrees" / name
    _git(project, "worktree", "add", "-q", str(path), "-b", f"worktree-{name}")
    (path / "calc.py").write_text(content)
    if commit:
        _git(path, "commit", "-qam", "travail")
    return path


def test_copies_are_listed_with_stats_and_diff(project: Path) -> None:
    copy = _agent_copy(
        project,
        "agent-1",
        "def additionner(a, b):\n    return a + b\n\ndef soustraire(a, b):\n    return a - b\n",
    )
    _agent_copy(
        project,
        "agent-vide",
        "def additionner(a, b):\n    return a + b\n",
        commit=False,
    )
    listed = worktrees.list_copies(str(project))
    assert len(listed) == 1
    assert field(listed, 0, "chemin") == str(copy.resolve())
    assert field(listed, 0, "enregistrements") == 1
    assert field(listed, 0, "fichiers") == ["calc.py"]
    assert field(listed, 0, "plus") == 3
    assert "+def soustraire" in worktrees.diff(str(project), str(copy))


def test_merge_brings_the_work_and_removes_the_copy(project: Path) -> None:
    copy = _agent_copy(
        project,
        "agent-2",
        "def additionner(a, b):\n    return a + b  # vérifié\n",
        commit=False,
    )
    message = worktrees.merge(str(project), str(copy))
    assert "fusionné" in message
    assert "vérifié" in (project / "calc.py").read_text()
    assert not copy.exists()
    branches = subprocess.run(
        ["git", "-C", str(project), "branch"], capture_output=True, text=True
    ).stdout
    assert "worktree-agent-2" not in branches


def test_conflict_is_aborted_cleanly(project: Path) -> None:
    copy = _agent_copy(project, "agent-3", "def additionner(a, b):\n    return b + a\n")
    (project / "calc.py").write_text("def additionner(x, y):\n    return x + y\n")
    _git(project, "commit", "-qam", "changement concurrent")
    with pytest.raises(worktrees.WorktreeError, match="mêmes lignes"):
        worktrees.merge(str(project), str(copy))
    status = subprocess.run(
        ["git", "-C", str(project), "status", "--porcelain"],
        capture_output=True,
        text=True,
    ).stdout
    assert status.strip() in ("", "?? .claude/")
    assert copy.exists()


def test_dirty_project_refuses_merge(project: Path) -> None:
    copy = _agent_copy(project, "agent-4", "x = 1\n")
    (project / "calc.py").write_text("modifié à la main\n")
    with pytest.raises(worktrees.WorktreeError, match="non enregistrées"):
        worktrees.merge(str(project), str(copy))


def test_abandon_and_foreign_paths(
    project: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    copy = _agent_copy(project, "agent-5", "x = 2\n")
    _git(project, "worktree", "lock", str(copy))
    assert "abandonnée" in worktrees.abandon(str(project), str(copy))
    assert not copy.exists()
    outside = tmp_path_factory.mktemp("ailleurs")
    _git(project, "worktree", "add", "-q", str(outside / "w"), "-b", "autre")
    with pytest.raises(worktrees.WorktreeError, match="n'existe pas"):
        worktrees.abandon(str(project), str(outside / "w"))
    assert (outside / "w").exists()
