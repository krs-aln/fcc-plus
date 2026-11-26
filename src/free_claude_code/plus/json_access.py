"""Lecture prudente des réponses JSON des services web (types vérifiés)."""

import httpx

from free_claude_code.core.json_types import JsonValue, load_json_value


def response_json(response: httpx.Response) -> JsonValue:
    try:
        return load_json_value(response.content)
    except ValueError:
        return None


def obj(value: JsonValue) -> dict[str, JsonValue]:
    return dict(value) if isinstance(value, dict) else {}


def arr(value: JsonValue) -> list[JsonValue]:
    return list(value) if isinstance(value, list) else []


def text(value: JsonValue) -> str:
    return value if isinstance(value, str) else ""


def field(value: JsonValue, *path: str | int) -> JsonValue:
    """``field(data, "choices", 0, "message")`` ou ``None`` si le chemin manque."""
    current = value
    for step in path:
        if isinstance(step, int):
            items = arr(current)
            current = items[step] if -len(items) <= step < len(items) else None
        else:
            current = obj(current).get(step)
    return current
