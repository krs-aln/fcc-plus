"""Résultat d'une vérification, tel que l'affiche l'assistant."""

from dataclasses import dataclass, field

from free_claude_code.core.json_types import JsonObject


@dataclass(frozen=True, slots=True)
class CheckLine:
    """Une ligne de vérification : « Python 3.14.10 ✓ », « FFmpeg manquant »…"""

    label: str
    ok: bool
    detail: str = ""
    # Identifiant d'une action proposée (ex. installer un outil), sinon vide.
    action: str = ""
    action_label: str = ""
    optional: bool = False

    def to_json(self) -> JsonObject:
        return {
            "label": self.label,
            "ok": self.ok,
            "detail": self.detail,
            "action": self.action,
            "action_label": self.action_label,
            "optional": self.optional,
        }


@dataclass(frozen=True, slots=True)
class CheckResult:
    ok: bool
    message: str
    lines: tuple[CheckLine, ...] = field(default_factory=tuple)

    def to_json(self) -> JsonObject:
        return {
            "ok": self.ok,
            "message": self.message,
            "lines": [line.to_json() for line in self.lines],
        }


def from_lines(lines: list[CheckLine], ok_message: str, ko_message: str) -> CheckResult:
    ok = all(line.ok or line.optional for line in lines)
    return CheckResult(ok, ok_message if ok else ko_message, tuple(lines))
