"""Onglet Plugins : catalogue des marketplaces, installation, activation par projet.

Tout passe par la commande officielle ``claude plugin … --json`` : FCC+ ne
réécrit pas la gestion des plugins, il la rend accessible en un clic.

- Le catalogue (plus de 4 000 plugins) est rangé sur le disque, pas en
  mémoire, et relu à chaque recherche : rien ne reste chargé au repos.
- « Ce projet seulement » installe en portée ``local`` (réglage du projet,
  jamais versionné) ; « Tous mes projets » en portée ``user``.
- Activer ou couper un plugin pour un projet écrit dans les réglages locaux
  de ce projet, sans toucher aux autres.
- Les plugins fournis par l'application Claude (``@builtin``, synchronisés)
  sont affichés sans bouton : FCC+ ne les modifie pas.
"""

import json
import os
import re
import shutil
import subprocess
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from importlib import util
from pathlib import Path

from free_claude_code.core.json_types import JsonObject, JsonValue, load_json_value

from ..assistant import tools
from ..json_access import arr, obj, text

OFFICIAL = "claude-plugins-official"
DIRECTORY = "anthropic-plugin-directory"
MARKETPLACE_LABELS = {
    OFFICIAL: "Officiels (Anthropic)",
    DIRECTORY: "Annuaire Anthropic (communauté)",
}
CATALOG_MAX_AGE = 3600  # secondes avant de relire les marketplaces
MAX_RESULTS = 60
MAX_DESCRIPTION = 400
COMMAND_TIMEOUT = 180  # une installation clone parfois un dépôt

_PLUGIN_ID = re.compile(r"^[A-Za-z0-9][\w.\-]*@[A-Za-z0-9][\w.\-]*$")
_MARKETPLACE_SOURCE = re.compile(
    r"^([A-Za-z0-9][\w.\-]*/[A-Za-z0-9][\w.\-]*|https://[\w.\-]+(/[\w.\-~%]+)+/?)$"
)

FAILURES = {
    "not_found": "Ce plugin n'existe plus dans sa marketplace. Clique sur « Actualiser le catalogue ».",
}


class PluginError(RuntimeError):
    """Opération refusée ou échouée, avec un message en français."""


@dataclass(frozen=True, slots=True)
class CommandResult:
    code: int
    stdout: str
    stderr: str


type Runner = Callable[[list[str], str | None], CommandResult]


def claude_command() -> str:
    """La commande ``claude`` de l'utilisateur, sinon celle livrée avec l'Agent SDK."""
    found = shutil.which("claude", path=tools.search_path())
    if found:
        return found
    spec = util.find_spec("claude_agent_sdk")
    if spec and spec.origin:
        bundled = Path(spec.origin).parent / "_bundled" / "claude"
        if bundled.is_file():
            return str(bundled)
    raise PluginError(
        "Claude Code est introuvable. Relance l'assistant d'installation pour l'installer."
    )


def run_claude(args: list[str], cwd: str | None) -> CommandResult:
    env = {**os.environ, "PATH": tools.search_path()}
    try:
        done = subprocess.run(
            [claude_command(), "plugin", *args],
            cwd=cwd or str(Path.home()),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=COMMAND_TIMEOUT,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise PluginError(
            "Claude Code n'a pas répondu à temps (3 minutes). Vérifie ta connexion Internet puis réessaie."
        ) from error
    return CommandResult(done.returncode, done.stdout, done.stderr)


def _json_lines(output: str) -> JsonValue:
    """Le résultat ``--json`` : tout le texte, sinon la dernière ligne JSON."""
    try:
        return load_json_value(output)
    except ValueError:
        pass
    for line in reversed(output.strip().splitlines()):
        try:
            return load_json_value(line)
        except ValueError:
            continue
    return None


def _fold(value: str) -> str:
    """Minuscules sans accents, pour chercher « securite » comme « sécurité »."""
    decomposed = unicodedata.normalize("NFKD", value.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _check_id(plugin_id: str) -> str:
    if not _PLUGIN_ID.match(plugin_id):
        raise PluginError("Nom de plugin invalide.")
    return plugin_id


def _check_project(project: str) -> str:
    if not project or not Path(project).is_dir():
        raise PluginError("Choisis d'abord un projet existant dans la barre de gauche.")
    return project


def marketplace_label(name: str) -> str:
    return MARKETPLACE_LABELS.get(name, name)


def _managed(entry: JsonObject) -> bool:
    return text(entry.get("id")).endswith("@builtin") or entry.get("scope") == "synced"


class PluginManager:
    def __init__(
        self,
        cache_file: Path,
        runner: Runner = run_claude,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._cache_file = cache_file
        self._run = runner
        self._clock = clock

    # ------------------------------------------------------------ commandes

    def _command(self, args: list[str], cwd: str | None = None) -> JsonObject:
        result = self._run([*args, "--json"], cwd)
        data = obj(_json_lines(result.stdout))
        if result.code == 0 and data.get("outcome", "ok") == "ok":
            return data
        code = text(data.get("failureCode"))
        detail = (
            text(data.get("message")) or result.stderr.strip() or result.stdout.strip()
        )
        if code in FAILURES:
            raise PluginError(FAILURES[code])
        if "command" in detail.lower() and "-y" in detail:
            raise PluginError(
                "Ce plugin s'installe en lançant un programme : par prudence, FCC+ ne le fait pas "
                "à ta place. Installe-le depuis un terminal si tu fais confiance à son auteur."
            )
        raise PluginError(
            f"Claude Code a refusé l'opération : {detail or 'raison inconnue'}"
        )

    # ------------------------------------------------------------ catalogue

    def _load_cache(self) -> JsonObject | None:
        try:
            data = obj(load_json_value(self._cache_file.read_bytes()))
        except OSError, ValueError:
            return None
        return data or None

    def refresh(self, update_marketplaces: bool = False) -> JsonObject:
        """Relit le catalogue des marketplaces et le range sur le disque."""
        if update_marketplaces:
            # Met à jour les copies locales des marketplaces (git pull) ;
            # une marketplace injoignable ne bloque pas les autres.
            self._run(["marketplace", "update"], None)
        result = self._run(["list", "--json", "--available"], None)
        data = obj(_json_lines(result.stdout))
        if result.code != 0 or "available" not in data:
            raise PluginError(
                "Impossible de lire le catalogue des plugins. Vérifie ta connexion Internet puis réessaie."
            )
        plugins: list[JsonValue] = []
        for raw in arr(data.get("available")):
            item = obj(raw)
            plugin_id = text(item.get("pluginId"))
            if not _PLUGIN_ID.match(plugin_id):
                continue
            installs = item.get("installCount")
            plugins.append(
                {
                    "id": plugin_id,
                    "nom": text(item.get("name")),
                    "description": text(item.get("description"))[:MAX_DESCRIPTION],
                    "marketplace": text(item.get("marketplaceName")),
                    "version": text(item.get("version")),
                    "installations": installs if isinstance(installs, int) else 0,
                }
            )
        catalog: JsonObject = {"lu_le": self._clock(), "plugins": plugins}
        self._cache_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._cache_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self._cache_file)
        return catalog

    def _catalog(self) -> JsonObject:
        cached = self._load_cache()
        read_at = cached.get("lu_le") if cached else None
        if (
            cached is None
            or not isinstance(read_at, (int, float))
            or self._clock() - read_at > CATALOG_MAX_AGE
        ):
            try:
                return self.refresh()
            except PluginError:
                if cached is not None:
                    return cached  # catalogue ancien plutôt que rien
                raise
        return cached

    # ------------------------------------------------------------ installés

    def installed(self, project: str) -> list[JsonObject]:
        """Plugins installés, vus depuis ce projet (actif ici ou non)."""
        result = self._run(["list", "--json"], project or None)
        entries = [obj(e) for e in arr(_json_lines(result.stdout))]
        if result.code != 0:
            raise PluginError("Impossible de lire la liste des plugins installés.")
        here = str(Path(project).resolve()) if project else ""
        merged: dict[str, JsonObject] = {}
        for entry in entries:
            plugin_id = text(entry.get("id"))
            if not plugin_id:
                continue
            scope = text(entry.get("scope"))
            project_path = text(entry.get("projectPath"))
            # Portées liées à un projet : « local » (réglages perso du projet)
            # et « project » (réglages partagés du projet).
            tied = scope in ("local", "project")
            local_here = tied and (
                not project_path
                or (bool(here) and str(Path(project_path).resolve()) == here)
            )
            view = merged.setdefault(
                plugin_id,
                {
                    "id": plugin_id,
                    "nom": plugin_id.split("@", 1)[0],
                    "marketplace": plugin_id.split("@", 1)[1]
                    if "@" in plugin_id
                    else "",
                    "version": text(entry.get("version")),
                    "gere": _managed(entry),
                    "actif": False,
                    "ici": False,  # installé pour ce projet (ou pour tous)
                    "portee": "",  # portée à désinstaller depuis ce projet
                    "autres_projets": 0,
                },
            )
            if entry.get("enabled") is True:
                view["actif"] = True
            if scope in ("user", "synced") or local_here:
                view["ici"] = True
                # Portée du projet d'abord : désinstaller ici ne touche pas les autres projets.
                if view["portee"] not in ("local", "project"):
                    view["portee"] = scope
            elif tied:
                count = view["autres_projets"]
                view["autres_projets"] = (count if isinstance(count, int) else 0) + 1
        return sorted(
            merged.values(),
            key=lambda v: (v["gere"] is True, text(v["nom"])),
        )

    # ------------------------------------------------------------ recherche

    def search(self, query: str = "", marketplace: str = "") -> JsonObject:
        """Recherche dans le catalogue (sans accents, tous les mots), officiels d'abord."""
        catalog = self._catalog()
        words = [w for w in _fold(query).split() if w]
        counts: dict[str, int] = {}
        found: list[JsonObject] = []
        for raw in arr(catalog.get("plugins")):
            item = obj(raw)
            source = text(item.get("marketplace"))
            haystack = _fold(f"{text(item.get('nom'))} {text(item.get('description'))}")
            if words and not all(w in haystack for w in words):
                continue
            counts[source] = counts.get(source, 0) + 1
            if marketplace and source != marketplace:
                continue
            found.append(item)

        def rank(item: JsonObject) -> tuple[int, int, int, str]:
            name = _fold(text(item.get("nom")))
            installs = item.get("installations")
            return (
                0 if words and name == " ".join(words) else 1,
                0 if text(item.get("marketplace")) == OFFICIAL else 1,
                -(installs if isinstance(installs, int) else 0),
                name,
            )

        found.sort(key=rank)
        results: list[JsonValue] = [
            {**item, "source": marketplace_label(text(item.get("marketplace")))}
            for item in found[:MAX_RESULTS]
        ]
        marketplaces: list[JsonValue] = [
            {"nom": name, "label": marketplace_label(name), "nombre": count}
            for name, count in sorted(
                counts.items(),
                key=lambda kv: (kv[0] != OFFICIAL, kv[0] != DIRECTORY, kv[0]),
            )
        ]
        return {
            "plugins": results,
            "total": len(found),
            "marketplaces": marketplaces,
        }

    # ------------------------------------------------------------ actions

    def install(self, plugin_id: str, project: str, everywhere: bool) -> str:
        _check_id(plugin_id)
        _check_project(project)
        scope = "user" if everywhere else "local"
        self._command(["install", plugin_id, "-s", scope], project)
        where = "tous tes projets" if everywhere else "ce projet"
        return f"Plugin « {plugin_id.split('@', 1)[0]} » installé pour {where}. Il sera utilisé dès la prochaine tâche."

    def set_enabled(self, plugin_id: str, project: str, enabled: bool) -> str:
        _check_id(plugin_id)
        _check_project(project)
        self._guard_managed(plugin_id, project)
        self._command(
            ["enable" if enabled else "disable", plugin_id, "-s", "local"], project
        )
        name = plugin_id.split("@", 1)[0]
        if enabled:
            return (
                f"« {name} » est actif dans ce projet (à partir de la prochaine tâche)."
            )
        return f"« {name} » est coupé dans ce projet. Il reste installé."

    def uninstall(self, plugin_id: str, project: str) -> str:
        _check_id(plugin_id)
        _check_project(project)
        view = self._guard_managed(plugin_id, project)
        scope = text(view.get("portee")) if view else ""
        if not scope:
            raise PluginError("Ce plugin n'est pas installé pour ce projet.")
        self._command(["uninstall", plugin_id, "-s", scope], project)
        name = plugin_id.split("@", 1)[0]
        if scope == "local":
            return f"« {name} » est désinstallé de ce projet."
        return f"« {name} » est désinstallé de tous tes projets."

    def _guard_managed(self, plugin_id: str, project: str) -> JsonObject | None:
        view = next((p for p in self.installed(project) if p["id"] == plugin_id), None)
        if view is not None and view["gere"] is True:
            raise PluginError(
                "Ce plugin est fourni par l'application Claude : gère-le depuis Claude, pas depuis FCC+."
            )
        return view

    def details(self, plugin_id: str, project: str) -> JsonObject:
        """Contenu d'un plugin installé et ce qu'il coûte en contexte à chaque tâche."""
        _check_id(plugin_id)
        result = self._run(["details", plugin_id], project or None)
        if result.code != 0:
            raise PluginError("Détails disponibles une fois le plugin installé.")
        return parse_details(result.stdout)

    # ------------------------------------------------------------ marketplaces

    def marketplaces(self) -> list[JsonObject]:
        result = self._run(["marketplace", "list", "--json"], None)
        listed: list[JsonObject] = [
            {
                "nom": DIRECTORY,
                "label": marketplace_label(DIRECTORY),
                "source": "Intégré à Claude Code",
                "retirable": False,
            }
        ]
        for raw in arr(_json_lines(result.stdout)):
            item = obj(raw)
            name = text(item.get("name"))
            if not name:
                continue
            listed.append(
                {
                    "nom": name,
                    "label": marketplace_label(name),
                    "source": text(item.get("repo"))
                    or text(item.get("url"))
                    or text(item.get("path")),
                    "retirable": name not in MARKETPLACE_LABELS,
                }
            )
        return listed

    def add_marketplace(self, source: str) -> str:
        source = source.strip()
        if not _MARKETPLACE_SOURCE.match(source):
            raise PluginError(
                "Indique un dépôt GitHub sous la forme « auteur/depot », ou une adresse https://."
            )
        data = self._command(["marketplace", "add", source])
        self.refresh()
        name = text(data.get("marketplace")) or source
        return f"Marketplace « {name} » ajoutée : ses plugins sont dans le catalogue."

    def remove_marketplace(self, name: str) -> str:
        if name in MARKETPLACE_LABELS or not re.match(r"^[A-Za-z0-9][\w.\-]*$", name):
            raise PluginError("Cette marketplace ne peut pas être retirée depuis FCC+.")
        self._command(["marketplace", "remove", name])
        self.refresh()
        return f"Marketplace « {name} » retirée, avec ses plugins."


_COUNT = re.compile(
    r"^\s*(Skills|Agents|Commands|Hooks|MCP servers|LSP servers) \((\d+)\)", re.M
)
_ALWAYS = re.compile(r"Always-on:\s*~?([\d.,]+)\s*(k?)\s*tok", re.I)
_DETAIL_LABELS = {
    "Skills": "competences",
    "Agents": "agents",
    "Commands": "commandes",
    "Hooks": "automatismes",
    "MCP servers": "serveurs_mcp",
    "LSP servers": "serveurs_lsp",
}


def parse_details(output: str) -> JsonObject:
    details: JsonObject = dict.fromkeys(_DETAIL_LABELS.values(), 0)
    for match in _COUNT.finditer(output):
        details[_DETAIL_LABELS[match.group(1)]] = int(match.group(2))
    always = _ALWAYS.search(output)
    tokens = 0
    if always:
        number = float(always.group(1).replace(",", ""))
        tokens = round(number * (1000 if always.group(2).lower() == "k" else 1))
    details["jetons_permanents"] = tokens
    # Automatismes et serveurs : du code qui tourne sur le Mac.
    runs_code = any(
        isinstance(details[k], int) and details[k] != 0
        for k in ("automatismes", "serveurs_mcp", "serveurs_lsp")
    )
    details["lance_du_code"] = runs_code
    return details
