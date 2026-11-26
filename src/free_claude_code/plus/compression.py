"""Compression du contexte : raccourcir les très longs résultats d'outils.

Les petits modèles rapides ont une fenêtre de contexte limitée. Un résultat
d'outil trop long (gros fichier, longue sortie de commande) est raccourci :
on garde le début et la fin, et on indique clairement ce qui a été retiré.
Aucun appel à un modèle n'est fait, donc aucun quota consommé.
"""

from dataclasses import dataclass

from free_claude_code.core.json_types import JsonObject, JsonValue

from .config import CompressionConfig

_HEAD_SHARE = 0.6
NOTICE = (
    "\n\n[… {removed} caractères retirés par FCC+ pour tenir dans le contexte "
    "du modèle. Relancez l'outil sur une partie précise si besoin. …]\n\n"
)


@dataclass(slots=True)
class CompressionReport:
    blocks: int = 0
    removed_chars: int = 0


def shorten(text: str, limit: int) -> tuple[str, int]:
    """Garde le début et la fin de ``text`` pour ne pas dépasser ``limit``."""
    if len(text) <= limit:
        return text, 0
    removed = len(text) - limit
    head = int(limit * _HEAD_SHARE)
    tail = limit - head
    return text[:head] + NOTICE.format(removed=removed) + text[-tail:], removed


def compress_tool_results(
    body: JsonObject, config: CompressionConfig, role: str | None
) -> CompressionReport:
    """Raccourcit en place les résultats d'outils trop longs de ``body``."""
    report = CompressionReport()
    if not config.actif or (config.roles and role not in config.roles):
        return report
    messages = body.get("messages")
    if not isinstance(messages, list):
        return report
    for message in messages:
        if not isinstance(message, dict) or not isinstance(
            message.get("content"), list
        ):
            continue
        for block in message["content"]:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                block["content"] = _shorten_content(
                    block.get("content"), config.seuil_caracteres, report
                )
    return report


def _shorten_content(
    content: JsonValue, limit: int, report: CompressionReport
) -> JsonValue:
    if isinstance(content, str):
        return _shorten_counted(content, limit, report)
    if isinstance(content, list):
        result: list[JsonValue] = []
        for part in content:
            if (
                isinstance(part, dict)
                and part.get("type") == "text"
                and isinstance(part.get("text"), str)
            ):
                part = {**part, "text": _shorten_counted(part["text"], limit, report)}
            result.append(part)
        return result
    return content


def _shorten_counted(text: str, limit: int, report: CompressionReport) -> str:
    shortened, removed = shorten(text, limit)
    if removed:
        report.blocks += 1
        report.removed_chars += removed
    return shortened
