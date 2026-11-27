"""Copies séparées des agents (git worktree) : liste, aperçu, fusion, abandon.

Le codeur de l'équipe travaille dans ``<projet>/.claude/worktrees/agent-…``,
sur une branche ``worktree-agent-…``. Rien n'arrive dans le projet tant que
l'utilisateur n'a pas cliqué sur « Fusionner ». Seules les copies rangées à
cet endroit peuvent être fusionnées ou abandonnées par FCC+.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from free_claude_code.core.json_types import JsonObject

from .team import identity_env

WORKTREES_DIR = Path(".claude") / "worktrees"
MAX_DIFF_CHARS = 200_000


class WorktreeError(RuntimeError):
    """Opération refusée, avec un message en français."""


def _git(
    cwd: str | Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git") or "git"
    full_env = {**os.environ, **env} if env else None
    return subprocess.run(
        [git, "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=False,
        env=full_env,
    )


@dataclass(frozen=True, slots=True)
class AgentCopy:
    path: Path
    branch: str
    locked: bool


def _copies(project: str) -> list[AgentCopy]:
    root = (Path(project) / WORKTREES_DIR).resolve()
    listing = _git(project, "worktree", "list", "--porcelain").stdout
    copies: list[AgentCopy] = []
    path: Path | None = None
    branch = ""
    locked = False
    for line in [*listing.splitlines(), ""]:
        if line.startswith("worktree "):
            path, branch, locked = (
                Path(line.removeprefix("worktree ")).resolve(),
                "",
                False,
            )
        elif line.startswith("branch "):
            branch = line.removeprefix("branch refs/heads/")
        elif line.startswith("locked"):
            locked = True
        elif not line and path is not None:
            if path.parent == root and branch:
                copies.append(AgentCopy(path, branch, locked))
            path = None
    return copies


def _find(project: str, raw_path: str) -> AgentCopy:
    wanted = Path(raw_path).resolve()
    for copy in _copies(project):
        if copy.path == wanted:
            return copy
    raise WorktreeError(
        "Cette copie n'existe pas (ou n'appartient pas à un agent FCC+)."
    )


def current_branch(project: str) -> str:
    return _git(project, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def _stats(project: str, copy: AgentCopy) -> JsonObject:
    base = current_branch(project)
    ahead = _git(
        project, "rev-list", "--count", f"{base}..{copy.branch}"
    ).stdout.strip()
    pending = [
        line
        for line in _git(copy.path, "status", "--porcelain").stdout.splitlines()
        if line
    ]
    plus = minus = 0
    files: set[str] = set()
    numstat = (
        _git(copy.path, "diff", "--numstat", f"{base}...HEAD").stdout
        + _git(copy.path, "diff", "--numstat", "HEAD").stdout
    )
    for line in numstat.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            plus += int(parts[0]) if parts[0].isdigit() else 0
            minus += int(parts[1]) if parts[1].isdigit() else 0
            files.add(parts[2])
    files.update(line[3:] for line in pending)
    return {
        "chemin": str(copy.path),
        "branche": copy.branch,
        "nom": copy.path.name,
        "enregistrements": int(ahead) if ahead.isdigit() else 0,
        "non_enregistres": len(pending),
        "fichiers": sorted(files),
        "plus": plus,
        "moins": minus,
        "en_cours": copy.locked,
    }


def list_copies(project: str) -> list[JsonObject]:
    """Copies d'agents ayant quelque chose à proposer (les vides sont ignorées)."""
    result: list[JsonObject] = []
    for copy in _copies(project):
        stats = _stats(project, copy)
        if stats["enregistrements"] or stats["non_enregistres"]:
            result.append(stats)
    return result


def diff(project: str, raw_path: str) -> str:
    """Toutes les modifications de la copie par rapport à la branche en cours."""
    copy = _find(project, raw_path)
    base = current_branch(project)
    text = (
        _git(copy.path, "diff", f"{base}...HEAD").stdout
        + _git(copy.path, "diff", "HEAD").stdout
    )
    for line in _git(copy.path, "status", "--porcelain").stdout.splitlines():
        if line.startswith("??"):
            name = line[3:]
            text += f"\n--- /dev/null\n+++ b/{name}\n(nouveau fichier non enregistré)\n"
    return text[:MAX_DIFF_CHARS]


def _remove(project: str, copy: AgentCopy) -> None:
    _git(project, "worktree", "unlock", str(copy.path))
    removed = _git(project, "worktree", "remove", "--force", str(copy.path))
    if removed.returncode != 0:
        raise WorktreeError(
            "La copie n'a pas pu être supprimée : " + removed.stderr.strip()
        )
    _git(project, "branch", "-D", copy.branch)


def merge(project: str, raw_path: str) -> str:
    """Fusionne la copie dans la branche en cours du projet, puis la supprime."""
    copy = _find(project, raw_path)
    if _git(project, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise WorktreeError(
            "Le projet a des modifications non enregistrées : enregistre-les ou "
            "annule-les avant de fusionner (pour ne rien mélanger)."
        )
    env = identity_env(project)
    if _git(copy.path, "status", "--porcelain").stdout.strip():
        _git(copy.path, "add", "-A", env=env)
        saved = _git(
            copy.path,
            "commit",
            "-q",
            "-m",
            "Travail de l'agent (enregistré par FCC+)",
            env=env,
        )
        if saved.returncode != 0:
            raise WorktreeError(
                "Le travail de l'agent n'a pas pu être enregistré : "
                + saved.stderr.strip()
            )
    base = current_branch(project)
    if _git(
        project, "rev-list", "--count", f"{base}..{copy.branch}"
    ).stdout.strip() in ("", "0"):
        _remove(project, copy)
        return "Rien à fusionner : la copie ne contenait aucune modification. Elle a été supprimée."
    merged = _git(
        project,
        "merge",
        "--no-ff",
        "--no-edit",
        "-m",
        f"Fusion du travail de l'agent ({copy.path.name})",
        copy.branch,
        env=env,
    )
    if merged.returncode != 0:
        conflicts = _git(
            project, "diff", "--name-only", "--diff-filter=U"
        ).stdout.split()
        _git(project, "merge", "--abort")
        detail = f" Fichiers en conflit : {', '.join(conflicts)}." if conflicts else ""
        raise WorktreeError(
            "Fusion impossible : la copie et le projet ont modifié les mêmes lignes."
            f"{detail} Rien n'a été changé ; demande à l'équipe de reprendre la copie."
        )
    _remove(project, copy)
    return f"Travail fusionné dans la branche « {base} »."


def abandon(project: str, raw_path: str) -> str:
    """Supprime la copie et sa branche (le travail de l'agent est perdu)."""
    copy = _find(project, raw_path)
    _remove(project, copy)
    return "Copie abandonnée : le projet n'a pas été modifié."
