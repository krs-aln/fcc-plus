"""Routage par contenu : choisir le bon modèle pour chaque requête.

1. Une image dans la conversation -> rôle « vision ».
2. Sinon, les règles par tâche sont testées dans l'ordre (niveau Claude Code,
   mots de la consigne, outils proposés, type d'agent).
3. Sinon, FCC applique son réglage habituel (MODEL, MODEL_OPUS...).

Le rôle choisi donne une liste de modèles : le premier est utilisé, les autres
deviennent les modèles de secours de cette requête.
"""

from dataclasses import dataclass

from loguru import logger

from free_claude_code.config.model_refs import ModelFallback, split_provider_model_ref
from free_claude_code.config.settings import Settings
from free_claude_code.core.json_types import JsonObject, JsonValue

from .config import AgentKind, PlusConfig, TaskRule

VISION_ROLE = "vision"
_TIERS = ("fable", "opus", "sonnet", "haiku")
_MODEL_SETTINGS = ("model", "model_fable", "model_opus", "model_sonnet", "model_haiku")

# Agents de l'équipe FCC+ (plus/equipe/agents/*.md).
_TEAM_MARKER = "tu fais partie de l'équipe fcc+"
_TEAM_LEAD_MARKER = "tu en es le chef de projet"

# Débuts des consignes système envoyées par Claude Code.
_SUBAGENT_MARKERS = ("you are an agent for claude code",)
_MAIN_MARKERS = (
    "you are claude code",
    "claude agent sdk",
    "you are an interactive cli tool",
    "you are an interactive agent",
)


@dataclass(frozen=True, slots=True)
class RouteChoice:
    role: str
    models: tuple[str, ...]
    reason: str


def contains_image(value: JsonValue) -> bool:
    """Vrai si un bloc image apparaît n'importe où (y compris dans un résultat d'outil)."""
    if isinstance(value, dict):
        if value.get("type") == "image":
            return True
        return any(contains_image(item) for item in value.values())
    if isinstance(value, list):
        return any(contains_image(item) for item in value)
    return False


def _text_of(value: JsonValue) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(
            item["text"]
            for item in value
            if isinstance(item, dict)
            and item.get("type") == "text"
            and isinstance(item.get("text"), str)
        )
    return ""


def system_text(body: JsonObject) -> str:
    return _text_of(body.get("system"))


def agent_kind(body: JsonObject) -> AgentKind:
    """Devine qui envoie la requête : agent principal, sous-agent ou appel utilitaire."""
    text = system_text(body).lower()
    if _TEAM_MARKER in text:
        # Équipe FCC+ : le chef de projet est l'agent principal de la tâche.
        return "principal" if _TEAM_LEAD_MARKER in text else "sous-agent"
    if any(marker in text for marker in _SUBAGENT_MARKERS):
        return "sous-agent"
    if any(marker in text for marker in _MAIN_MARKERS) and body.get("tools"):
        return "principal"
    return "utilitaire"


def last_instruction(body: JsonObject) -> str:
    """Dernière consigne écrite (pas un simple résultat d'outil) côté utilisateur.

    Elle reste la même pendant toute la boucle d'outils d'une tâche, ce qui
    garde le même modèle du début à la fin de la tâche.
    """
    messages = body.get("messages")
    if not isinstance(messages, list):
        return ""
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        text = _text_of(message.get("content"))
        if text.strip():
            return text
    return ""


def requested_tier(body: JsonObject) -> str | None:
    model = body.get("model")
    if not isinstance(model, str):
        return None
    normalized = model.lower()
    return next((tier for tier in _TIERS if tier in normalized), None)


def tool_names(body: JsonObject) -> frozenset[str]:
    tools = body.get("tools")
    if not isinstance(tools, list):
        return frozenset()
    return frozenset(
        tool["name"].lower()
        for tool in tools
        if isinstance(tool, dict) and isinstance(tool.get("name"), str)
    )


def _rule_matches(
    rule: TaskRule,
    *,
    tier: str | None,
    instruction: str,
    tools: frozenset[str],
    agent: AgentKind,
) -> bool:
    if rule.niveaux and tier not in rule.niveaux:
        return False
    if rule.agents and agent not in rule.agents:
        return False
    if rule.mots_cles and not any(word in instruction for word in rule.mots_cles):
        return False
    allowed = frozenset(rule.outils_seulement)
    return not rule.outils_seulement or bool(tools and tools <= allowed)


def choose_route(
    body: JsonObject,
    config: PlusConfig,
    settings: Settings,
    *,
    agent: AgentKind,
) -> RouteChoice | None:
    """Choisit le rôle et ses modèles, ou ``None`` pour garder le routage FCC."""
    if contains_image(body.get("messages")) or contains_image(body.get("system")):
        choice = _role_choice(VISION_ROLE, "image détectée", config, settings)
        if choice is not None:
            return choice
        logger.warning(
            "FCC+ : image détectée mais aucun modèle « vision » utilisable n'est réglé"
        )
    tier = requested_tier(body)
    instruction = last_instruction(body).lower()
    tools = tool_names(body)
    for index, rule in enumerate(config.regles, start=1):
        if _rule_matches(
            rule, tier=tier, instruction=instruction, tools=tools, agent=agent
        ):
            choice = _role_choice(rule.role, f"règle n°{index}", config, settings)
            if choice is not None:
                return choice
    return None


def _role_choice(
    role: str, reason: str, config: PlusConfig, settings: Settings
) -> RouteChoice | None:
    resolved = (resolve_alias(model, settings) for model in config.roles.get(role, ()))
    models = tuple(
        dict.fromkeys(model for model in resolved if _usable(model, settings))
    )
    if not models:
        return None
    return RouteChoice(role=role, models=models, reason=reason)


def resolve_alias(model_ref: str, settings: Settings) -> str:
    """``freellmapi/auto`` -> ``custom_…/auto`` d'après le nom du fournisseur personnalisé."""
    provider, separator, model = model_ref.partition("/")
    if not separator or provider in settings.provider_ids:
        return model_ref
    wanted = provider.strip().casefold()
    for definition in settings.custom_providers:
        if definition.display_name.casefold() == wanted:
            return f"{definition.provider_id}/{model}"
    return model_ref


def _usable(model_ref: str, settings: Settings) -> bool:
    try:
        provider_id, _model = split_provider_model_ref(model_ref)
    except ValueError:
        logger.warning(
            "FCC+ : modèle « {} » ignoré (format fournisseur/modèle)", model_ref
        )
        return False
    if provider_id not in settings.provider_ids:
        logger.warning(
            "FCC+ : modèle « {} » ignoré, le fournisseur « {} » n'est pas configuré",
            model_ref,
            provider_id,
        )
        return False
    return True


def settings_for_route(settings: Settings, choice: RouteChoice) -> Settings:
    """Réglages FCC pour cette seule requête : le modèle du rôle, puis ses secours.

    Pour la vision, seuls les modèles du rôle servent de secours (un modèle
    texte ne saurait pas lire l'image). Pour les autres rôles, la liste de
    secours générale de FCC est ajoutée à la fin.
    """
    primary, *rest = choice.models
    fallbacks = [ModelFallback(model=model) for model in rest]
    if choice.role != VISION_ROLE:
        known = set(choice.models)
        fallbacks.extend(
            entry
            for entry in settings.model_fallbacks or ()
            if entry.model not in known
        )
    update: dict[str, object] = dict.fromkeys(_MODEL_SETTINGS, primary)
    update["model_fallbacks"] = tuple(fallbacks) or None
    return settings.model_copy(update=update)
