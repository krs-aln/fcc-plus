"""Compression des longs résultats d'outils."""

from free_claude_code.core.json_types import JsonObject, JsonValue
from free_claude_code.plus.compression import compress_tool_results, shorten
from free_claude_code.plus.config import CompressionConfig
from tests.plus.json_path import text_at

CONFIG = CompressionConfig(seuil_caracteres=1_000, roles=("rapide",))


def _body(content: JsonValue) -> JsonObject:
    return {
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "t", "content": content}
                ],
            }
        ]
    }


def test_shorten_keeps_head_and_tail() -> None:
    text = "DEBUT" + "x" * 5_000 + "FIN"
    result, removed = shorten(text, 1_000)
    assert result.startswith("DEBUT") and result.endswith("FIN")
    assert removed == len(text) - 1_000
    assert "retirés par FCC+" in result


def test_short_text_is_unchanged() -> None:
    assert shorten("court", 1_000) == ("court", 0)


def test_long_tool_results_are_shortened_for_listed_roles() -> None:
    body = _body(
        [{"type": "text", "text": "a" * 3_000}, {"type": "text", "text": "court"}]
    )
    report = compress_tool_results(body, CONFIG, "rapide")
    assert report.blocks == 1
    assert len(text_at(body, "messages", 0, "content", 0, "content", 0, "text")) < 1_300
    assert text_at(body, "messages", 0, "content", 0, "content", 1, "text") == "court"


def test_string_tool_result_is_shortened() -> None:
    body = _body("b" * 3_000)
    compress_tool_results(body, CONFIG, "rapide")
    assert len(text_at(body, "messages", 0, "content", 0, "content")) < 1_300


def test_other_roles_are_untouched_unless_roles_empty() -> None:
    body = _body("b" * 3_000)
    assert compress_tool_results(body, CONFIG, "code").blocks == 0
    all_roles = CompressionConfig(seuil_caracteres=1_000, roles=())
    assert compress_tool_results(body, all_roles, None).blocks == 1
