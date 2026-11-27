"""Équipe d'agents FCC+ (phase 4a).

L'équipe est un petit plugin Claude Code livré avec FCC+ (``plus/equipe``) :
six agents en français. Il n'est chargé que dans les tâches lancées depuis
l'application : les projets de l'utilisateur ne reçoivent aucun fichier, et
son Claude Code habituel n'est pas modifié.

Le chef de projet est l'agent principal de la tâche (option ``--agent``) ;
il confie le travail aux autres agents. Le codeur travaille dans une copie
séparée du projet (git worktree), partie de la branche en cours.
"""

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from ..config import PlusConfig
from .settings import model_label

PLUGIN_NAME = "fccplus-equipe"
MAIN_AGENT = f"{PLUGIN_NAME}:chef-de-projet"
AGENT_IDENTITY = ("FCC+ (agent)", "agent@fccplus.invalid")

# Nom affiché dans l'interface pour chaque agent de l'équipe.
TEAM_LABELS = {
    "chef-de-projet": "Chef de projet",
    "architecte": "Architecte",
    "codeur": "Codeur",
    "testeur": "Testeur",
    "relecteur": "Relecteur",
    "analyste-visuel": "Analyste visuel",
}


def plugin_dir() -> Path:
    return Path(str(resources.files("free_claude_code.plus"))) / "equipe"


@dataclass(frozen=True, slots=True)
class TeamSetup:
    """Ce que l'équipe ajoute aux options d'une session Claude Code."""

    plugins: list[dict[str, str]]
    extra_args: dict[str, str | None]
    settings: str
    env: dict[str, str] = field(default_factory=dict)


def _git(project: str, *args: str) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git") or "git"
    return subprocess.run(
        [git, "-C", project, *args], capture_output=True, text=True, check=False
    )


def is_git_repo(project: str) -> bool:
    """Vrai si le projet est un dépôt Git avec au moins un enregistrement (commit)."""
    return _git(project, "rev-parse", "--verify", "HEAD").returncode == 0


def identity_env(project: str) -> dict[str, str]:
    """Identité des enregistrements faits par les agents, si le projet n'en a pas."""
    if _git(project, "config", "user.name").stdout.strip():
        return {}
    name, email = AGENT_IDENTITY
    return {
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
    }


def team_setup(project: str, max_agents: int) -> TeamSetup | None:
    """Options de l'équipe pour ce projet, ou ``None`` si elle ne peut pas servir.

    Les copies séparées exigent un dépôt Git : sans Git, la tâche se fait
    sans l'équipe (l'interface propose alors d'activer Git).
    """
    if not is_git_repo(project):
        return None
    return TeamSetup(
        plugins=[{"type": "local", "path": str(plugin_dir())}],
        extra_args={"agent": MAIN_AGENT},
        # Les copies partent de la branche en cours, pas de la branche par défaut.
        settings=json.dumps({"worktree": {"baseRef": "head"}}),
        env={
            "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS": str(max(1, max_agents)),
            **identity_env(project),
        },
    )


def agent_label(task_type: str) -> str:
    """« fccplus-equipe:codeur » -> « Codeur » ; autres agents : nom lisible."""
    short = task_type.removeprefix(f"{PLUGIN_NAME}:")
    return TEAM_LABELS.get(short, short.replace("-", " ").capitalize() or "Sous-agent")


DEFAULT_GITIGNORE = """# Ajouté par FCC+ à l'activation de Git (fichiers à ne jamais enregistrer)
.env
.env.*
*.key
*.pem
node_modules/
.venv/
__pycache__/
.DS_Store
.fccplus/
.claude/worktrees/
"""


def init_git(project: str) -> str:
    """Active Git dans un projet (premier enregistrement local, jamais envoyé)."""
    if is_git_repo(project):
        return "Git est déjà actif dans ce projet."
    gitignore = Path(project) / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(DEFAULT_GITIGNORE, encoding="utf-8")
    steps = (("init", "-q"), ("add", "-A"))
    for step in steps:
        if (result := _git(project, *step)).returncode != 0:
            raise RuntimeError(result.stderr.strip() or "Git a refusé l'opération.")
    env_identity = identity_env(project)
    args = ["commit", "-q", "--allow-empty", "-m", "Point de départ (FCC+)"]
    if env_identity:
        args = [
            "-c",
            f"user.name={AGENT_IDENTITY[0]}",
            "-c",
            f"user.email={AGENT_IDENTITY[1]}",
            *args,
        ]
    if (result := _git(project, *args)).returncode != 0:
        raise RuntimeError(
            result.stderr.strip() or "Premier enregistrement impossible."
        )
    return "Git est activé : l'équipe peut travailler dans des copies séparées."


# Rôle FCC+ utilisé selon le niveau demandé par l'agent (règles par défaut).
LEVEL_ROLE = {"opus": "raisonnement", "sonnet": "code", "haiku": "rapide"}
TEAM_DESCRIPTIONS = {
    "chef-de-projet": "Comprend la demande, découpe, répartit et vérifie",
    "architecte": "Structure et fichiers à toucher (lecture seule)",
    "codeur": "Écrit le code dans une copie séparée",
    "testeur": "Écrit et lance les tests",
    "relecteur": "Bugs et failles avant validation (lecture seule)",
    "analyste-visuel": "Captures, graphiques, maquettes",
}


def _frontmatter(text: str) -> dict[str, str]:
    lines = text.split("---", 2)[1].splitlines() if text.startswith("---") else []
    return {
        key.strip(): value.strip()
        for key, sep, value in (line.partition(":") for line in lines)
        if sep
    }


def team_members(config: PlusConfig | None) -> list[dict[str, str]]:
    """Les agents de l'équipe, avec le modèle gratuit qu'ils utiliseront."""
    roles = config.roles if config else {}
    members: list[dict[str, str]] = []
    for name in TEAM_LABELS:
        meta = _frontmatter(
            (plugin_dir() / "agents" / f"{name}.md").read_text(encoding="utf-8")
        )
        level = meta.get("model", "")
        # L'analyste visuel reçoit des images : FCC+ le route vers le rôle vision.
        role = "vision" if name == "analyste-visuel" else LEVEL_ROLE.get(level, "")
        models = roles.get(role, ())
        members.append(
            {
                "id": name,
                "nom": TEAM_LABELS[name],
                "role": TEAM_DESCRIPTIONS[name],
                "niveau": level,
                "modele": model_label(models[0]) if models else "réglage FCC",
                "copie_separee": "oui"
                if meta.get("isolation") == "worktree"
                else "non",
            }
        )
    return members


def copy_to_project(project: str) -> list[str]:
    """Copie l'équipe dans ``<projet>/.claude/agents`` (pour fcc-claude en terminal)."""
    target = Path(project) / ".claude" / "agents"
    target.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for source in sorted((plugin_dir() / "agents").glob("*.md")):
        destination = target / source.name
        destination.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        written.append(str(destination))
    return written
