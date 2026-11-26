"""Lecture typée d'un chemin dans un JSON, pour les tests FCC+."""

from free_claude_code.core.json_types import JsonValue


def at(value: JsonValue, *path: str | int) -> JsonValue:
    """``at(body, "messages", 0, "content")`` ; échoue clairement si le chemin n'existe pas."""
    current = value
    for step in path:
        if isinstance(step, int):
            assert isinstance(current, list), f"liste attendue avant [{step}]"
            current = current[step]
        else:
            assert isinstance(current, dict), f"objet attendu avant [{step!r}]"
            current = current[step]
    return current


def text_at(value: JsonValue, *path: str | int) -> str:
    result = at(value, *path)
    assert isinstance(result, str)
    return result
