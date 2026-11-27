"""Routage vision et par tâche, avec les chaînes de secours par rôle."""

import pytest

from free_claude_code.config.custom_providers import CustomProviderDefinition
from free_claude_code.config.model_refs import ModelFallback
from free_claude_code.config.settings import Settings
from free_claude_code.core.json_types import JsonObject, JsonValue
from free_claude_code.plus.config import PlusConfig, TaskRule
from free_claude_code.plus.routing import (
    agent_kind,
    choose_route,
    contains_image,
    last_instruction,
    resolve_alias,
    settings_for_route,
)

PNG = {
    "type": "image",
    "source": {"type": "base64", "media_type": "image/png", "data": "iVBO"},
}

_EMPTY: JsonObject = {}

CONFIG = PlusConfig(
    roles={
        "vision": ("nvidia_nim/vision-a", "nvidia_nim/vision-b"),
        "raisonnement": ("nvidia_nim/reasoner",),
        "code": ("nvidia_nim/coder", "groq/coder-backup"),
        "rapide": ("groq/fast",),
    },
    regles=(
        TaskRule(role="raisonnement", mots_cles=("planifie", "plan mode is active")),
        TaskRule(role="rapide", outils_seulement=("read", "grep", "glob")),
        TaskRule(role="rapide", niveaux=("haiku",)),
        TaskRule(role="code", niveaux=("sonnet", "opus")),
    ),
)


def _body(
    *messages: JsonObject, model: str = "claude-sonnet-4-5", **extra: JsonValue
) -> JsonObject:
    return {"model": model, "max_tokens": 10, "messages": list(messages), **extra}


def _route(body: JsonObject, config: PlusConfig = CONFIG):
    return choose_route(body, config, Settings(), agent=agent_kind(body))


def test_image_goes_to_vision_role() -> None:
    body = _body({"role": "user", "content": [{"type": "text", "text": "décris"}, PNG]})
    choice = _route(body)
    assert choice is not None
    assert choice.role == "vision"
    assert choice.models == ("nvidia_nim/vision-a", "nvidia_nim/vision-b")


def test_image_inside_tool_result_goes_to_vision_role() -> None:
    body = _body(
        {"role": "user", "content": "lis capture.png"},
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "t", "name": "Read", "input": {}}],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "t", "content": [PNG]}],
        },
    )
    assert contains_image(body["messages"])
    choice = _route(body)
    assert choice is not None and choice.role == "vision"


def test_text_only_follows_task_rules_by_tier() -> None:
    sonnet = _route(_body({"role": "user", "content": "corrige le bug"}))
    haiku = _route(
        _body({"role": "user", "content": "titre"}, model="claude-haiku-4-5")
    )
    assert sonnet is not None and sonnet.role == "code"
    assert haiku is not None and haiku.role == "rapide"


def test_keywords_use_last_written_instruction_through_tool_loop() -> None:
    body = _body(
        {"role": "user", "content": "Planifie la refonte du module paiement"},
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "t", "name": "Read", "input": {}}],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "t", "content": "..."}],
        },
    )
    assert last_instruction(body).startswith("Planifie")
    choice = _route(body)
    assert choice is not None and choice.role == "raisonnement"


def test_file_search_agent_with_read_only_tools_goes_fast() -> None:
    tools = [
        {"name": name, "input_schema": _EMPTY} for name in ("Read", "Grep", "Glob")
    ]
    body = _body({"role": "user", "content": "trouve la config"}, tools=tools)
    choice = _route(body)
    assert choice is not None and choice.role == "rapide"


def test_no_matching_rule_keeps_fcc_routing() -> None:
    config = PlusConfig(roles={"code": ("nvidia_nim/coder",)}, regles=())
    assert _route(_body({"role": "user", "content": "bonjour"}), config) is None


def test_unconfigured_provider_is_skipped(caplog: pytest.LogCaptureFixture) -> None:
    config = PlusConfig(roles={"vision": ("custom_inconnu/x", "nvidia_nim/vision-b")})
    body = _body({"role": "user", "content": [PNG]})
    choice = _route(body, config)
    assert choice is not None and choice.models == ("nvidia_nim/vision-b",)


def test_agent_kind_detection() -> None:
    tools = [{"name": "Bash", "input_schema": _EMPTY}]
    main = _body(
        system="You are Claude Code, Anthropic's official CLI for Claude.", tools=tools
    )
    sub = _body(
        system=[
            {"type": "text", "text": "You are an agent for Claude Code, Anthropic's..."}
        ]
    )
    util = _body(system="Generate a short title for this conversation.")
    assert agent_kind(main) == "principal"
    assert agent_kind(sub) == "sous-agent"
    assert agent_kind(util) == "utilitaire"


def test_agent_rule_condition() -> None:
    config = PlusConfig(
        roles={"rapide": ("groq/fast",)},
        regles=(TaskRule(role="rapide", agents=("sous-agent",)),),
    )
    sub = _body(
        {"role": "user", "content": "x"}, system="You are an agent for Claude Code"
    )
    main = _body({"role": "user", "content": "x"})
    assert _route(sub, config) is not None
    assert _route(main, config) is None


def test_alias_resolves_custom_provider_by_name() -> None:
    provider = CustomProviderDefinition(
        provider_id="custom_" + "a" * 32,
        display_name="FreeLLMAPI",
        base_url="http://127.0.0.1:3001/v1",
    )
    settings = Settings(custom_providers=(provider,))
    assert resolve_alias("freellmapi/auto", settings) == f"custom_{'a' * 32}/auto"
    assert resolve_alias("nvidia_nim/x", settings) == "nvidia_nim/x"
    config = PlusConfig(
        roles={"code": ("freellmapi/auto",)}, regles=(TaskRule(role="code"),)
    )
    choice = choose_route(
        _body({"role": "user", "content": "x"}), config, settings, agent="principal"
    )
    assert choice is not None and choice.models == (f"custom_{'a' * 32}/auto",)


def test_settings_for_route_sets_primary_and_role_fallbacks() -> None:
    settings = Settings(
        model="nvidia_nim/default",
        model_fallbacks=(
            ModelFallback(model="groq/global"),
            ModelFallback(model="groq/coder-backup"),
        ),
    )
    body = _body({"role": "user", "content": "x"})
    choice = choose_route(body, CONFIG, settings, agent="principal")
    assert choice is not None
    routed = settings_for_route(settings, choice)
    assert (
        routed.model == routed.model_sonnet == routed.model_haiku == "nvidia_nim/coder"
    )
    assert [entry.model for entry in routed.model_fallbacks or ()] == [
        "groq/coder-backup",
        "groq/global",
    ]
    assert settings.model == "nvidia_nim/default"


def test_vision_route_does_not_add_text_only_global_fallbacks() -> None:
    settings = Settings(model_fallbacks=(ModelFallback(model="groq/text-only"),))
    choice = choose_route(
        _body({"role": "user", "content": [PNG]}), CONFIG, settings, agent="principal"
    )
    assert choice is not None
    routed = settings_for_route(settings, choice)
    assert [entry.model for entry in routed.model_fallbacks or ()] == [
        "nvidia_nim/vision-b"
    ]


def test_team_agents_are_classified() -> None:
    lead = _body(system="Tu fais partie de l'équipe FCC+ : tu en es le chef de projet.")
    coder = _body(system="Tu fais partie de l'équipe FCC+ : tu en es le codeur.")
    assert agent_kind(lead) == "principal"
    assert agent_kind(coder) == "sous-agent"
