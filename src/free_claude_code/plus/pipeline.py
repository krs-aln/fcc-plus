"""Préparation FCC+ d'une requête Claude Code, avant son envoi au fournisseur.

Ordre des étapes :
1. filtre anti-secrets (masquer ou bloquer) ;
2. routage vision / par tâche, avec ses modèles de secours ;
3. compression des longs résultats d'outils ;
4. cache des réponses ;
5. file d'attente avec priorités.
"""

import copy
from dataclasses import dataclass

from loguru import logger

from free_claude_code.config.settings import Settings
from free_claude_code.core.json_types import JsonObject

from .cache import CachedResponse, ResponseCache, cache_key
from .compression import compress_tool_results
from .config import AgentKind, PlusConfig, load_plus_config
from .priority import Release, shared_gate
from .routing import agent_kind, choose_route, settings_for_route
from .routing_log import record_route
from .secrets_filter import filter_secrets


@dataclass(slots=True)
class PreparedMessages:
    body: JsonObject
    settings: Settings
    config: PlusConfig
    agent: AgentKind
    role: str | None
    cache: ResponseCache | None
    cache_key: str | None

    def cached_response(self) -> CachedResponse | None:
        if self.cache is None or self.cache_key is None:
            return None
        response = self.cache.lookup(self.cache_key)
        if response is not None:
            logger.info("FCC+ : réponse servie depuis le cache (aucun quota utilisé)")
        return response

    def capture(self, response: object) -> object:
        if self.cache is None or self.cache_key is None:
            return response
        return self.cache.capture(self.cache_key, response)

    async def wait_turn(self) -> Release | None:
        """Attend son tour dans la file commune ; ``None`` si la file est coupée."""
        queue = self.config.file_attente
        if not queue.actif:
            return None
        gate = shared_gate(queue.max_simultanees)
        priority = queue.priorites.get(
            self.agent, max(queue.priorites.values(), default=0)
        )
        if gate.waiting or gate.active >= queue.max_simultanees:
            logger.info(
                "FCC+ : {} en file d'attente ({} en cours, {} en attente)",
                self.agent,
                gate.active,
                gate.waiting,
            )
        return await gate.acquire(priority)


def prepare_messages(
    body: JsonObject,
    settings: Settings,
    *,
    config: PlusConfig | None = None,
) -> PreparedMessages | None:
    """Applique FCC+ à une requête ``/v1/messages``. ``None`` si FCC+ est inactif.

    Lève ``InvalidRequestError`` si le filtre anti-secrets bloque l'envoi.
    """
    config = config or load_plus_config()
    if config is None:
        return None
    body = copy.deepcopy(body)
    agent = agent_kind(body)

    scan = filter_secrets(body, config.anti_secrets, settings)

    choice = choose_route(body, config, settings, agent=agent)
    role = choice.role if choice is not None else None
    if choice is not None:
        settings = settings_for_route(settings, choice)

    compression = compress_tool_results(body, config.compression, role)

    cache = ResponseCache(config.cache) if config.cache.actif else None
    key = cache_key(
        {**body, "_fccplus_models": list(choice.models) if choice else None}
    )

    logger.info(
        "FCC+ : agent={} rôle={} {}{}{}",
        agent,
        role or "réglage FCC",
        f"({choice.reason}) modèles={', '.join(choice.models)}" if choice else "",
        f" | secrets masqués : {scan.summary()}" if scan.total else "",
        (
            f" | {compression.blocks} résultat(s) d'outil raccourci(s), "
            f"{compression.removed_chars} caractères retirés"
            if compression.blocks
            else ""
        ),
    )
    record_route(
        agent,
        role or "réglage FCC",
        choice.models[0] if choice else str(body.get("model", "")),
        scan.total,
    )
    return PreparedMessages(
        body=body,
        settings=settings,
        config=config,
        agent=agent,
        role=role,
        cache=cache,
        cache_key=key if cache is not None else None,
    )
