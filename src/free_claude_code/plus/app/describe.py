"""Traduction des messages de Claude Code en blocs simples pour l'interface.

Chaque action d'outil reçoit un résumé en français (« Modification de … »,
« Commande : … ») ; les modifications de fichiers gardent l'avant/après pour
l'aperçu des différences.
"""

from free_claude_code.core.json_types import JsonObject, JsonValue

from ..json_access import arr, obj, text

PREVIEW_CHARS = 600


def _short_path(path: str) -> str:
    parts = path.rstrip("/").split("/")
    return "/".join(parts[-3:]) if len(parts) > 3 else path


def tool_summary(name: str, tool_input: JsonValue) -> str:
    data = obj(tool_input)
    path = _short_path(text(data.get("file_path")) or text(data.get("path")))
    match name:
        case "Read":
            return f"Lecture de {path}"
        case "Edit" | "MultiEdit":
            return f"Modification de {path}"
        case "Write":
            return f"Création de {path}"
        case "NotebookEdit":
            return f"Modification du carnet {path}"
        case "Bash":
            return "Commande : " + (
                text(data.get("description")) or text(data.get("command"))
            )
        case "Grep":
            return f"Recherche de « {text(data.get('pattern'))} »"
        case "Glob":
            return f"Recherche de fichiers {text(data.get('pattern'))}"
        case "WebFetch":
            return f"Lecture de la page {text(data.get('url'))}"
        case "WebSearch":
            return f"Recherche web « {text(data.get('query'))} »"
        case "Task" | "Agent":
            return "Lancement d'un sous-agent : " + text(data.get("description"))
        case "TodoWrite":
            return "Mise à jour de la liste des tâches"
        case _:
            return f"Outil {name}"


def _diff(name: str, tool_input: JsonValue) -> JsonObject | None:
    data = obj(tool_input)
    path = text(data.get("file_path"))
    if name == "Edit":
        return {
            "fichier": path,
            "avant": text(data.get("old_string")),
            "apres": text(data.get("new_string")),
        }
    if name == "Write":
        return {"fichier": path, "avant": "", "apres": text(data.get("content"))}
    if name == "MultiEdit":
        edits = [obj(e) for e in arr(data.get("edits"))]
        return {
            "fichier": path,
            "avant": "\n…\n".join(text(e.get("old_string")) for e in edits),
            "apres": "\n…\n".join(text(e.get("new_string")) for e in edits),
        }
    return None


def _result_text(content: JsonValue) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(
        text(obj(part).get("text"))
        for part in arr(content)
        if obj(part).get("type") == "text"
    )


def convert_blocks(content: JsonValue) -> list[JsonObject]:
    """Blocs bruts (format de l'API Anthropic) -> blocs de l'interface."""
    if isinstance(content, str):
        return [{"k": "texte", "texte": content}] if content.strip() else []
    blocks: list[JsonObject] = []
    for raw in arr(content):
        block = obj(raw)
        kind = block.get("type")
        if kind == "text" and text(block.get("text")).strip():
            blocks.append({"k": "texte", "texte": text(block.get("text"))})
        elif kind == "tool_use":
            name = text(block.get("name"))
            tool_input = block.get("input")
            blocks.append(
                {
                    "k": "outil",
                    "id": text(block.get("id")),
                    "nom": name,
                    "resume": tool_summary(name, tool_input),
                    "diff": _diff(name, tool_input),
                    "commande": text(obj(tool_input).get("command"))
                    if name == "Bash"
                    else "",
                }
            )
        elif kind == "tool_result":
            body = _result_text(block.get("content"))
            blocks.append(
                {
                    "k": "resultat",
                    "id": text(block.get("tool_use_id")),
                    "erreur": block.get("is_error") is True,
                    "apercu": body[:PREVIEW_CHARS],
                }
            )
        elif kind == "image":
            blocks.append({"k": "image"})
    return blocks


def is_tool_result_only(content: JsonValue) -> bool:
    items = arr(content)
    return bool(items) and all(obj(i).get("type") == "tool_result" for i in items)
