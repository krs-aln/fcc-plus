"""Filtre anti-secrets : rien de secret ne part chez un fournisseur de modèles.

Le filtre parcourt le texte de la conversation (consignes système, messages,
résultats et appels d'outils) et masque ou bloque :
- les clés et jetons au format reconnaissable (NVIDIA, OpenAI, GitHub, AWS...) ;
- les clés privées ;
- les valeurs sensibles d'un fichier ``.env`` ou d'une configuration
  (``PASSWORD=...``, ``"api_key": "..."``) ;
- les clés réellement configurées dans FCC ;
- les motifs ajoutés par l'utilisateur.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from pydantic import SecretStr

from free_claude_code.application.errors import InvalidRequestError
from free_claude_code.config.settings import Settings
from free_claude_code.core.json_types import JsonObject, JsonValue

from .config import SecretsConfig

MASK_TEMPLATE = "[SECRET MASQUÉ PAR FCC+ : {}]"

# Champs techniques jamais modifiés (identifiants, signatures, images...).
_SKIPPED_KEYS = frozenset(
    {
        "type",
        "id",
        "tool_use_id",
        "name",
        "signature",
        "data",
        "source",
        "media_type",
        "cache_control",
        "role",
        "citations",
    }
)

_KNOWN_FORMATS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern))
    for name, pattern in (
        (
            "cle_privee",
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]+?"
            r"-----END [A-Z0-9 ]*PRIVATE KEY-----",
        ),
        ("cle_anthropic", r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
        ("cle_openai", r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}"),
        ("cle_nvidia", r"\bnvapi-[A-Za-z0-9_-]{20,}"),
        ("cle_groq", r"\bgsk_[A-Za-z0-9]{20,}"),
        ("cle_google", r"\bAIza[0-9A-Za-z_-]{35}"),
        (
            "jeton_github",
            r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,})",
        ),
        ("cle_aws", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        ("jeton_slack", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
        ("cle_stripe", r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"),
        ("cle_huggingface", r"\bhf_[A-Za-z0-9]{30,}"),
        ("cle_freellmapi", r"\bfreellmapi-[A-Za-z0-9_-]{16,}"),
        (
            "jeton_jwt",
            r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
        ),
    )
)

_SENSITIVE_NAME = (
    r"[A-Za-z0-9_.-]*(?:secret|token|password|passwd|pwd|mot_?de_?passe|"
    r"api[_-]?key|apikey|private[_-]?key|access[_-]?key|credential)[A-Za-z0-9_.-]*"
)
# Ligne de .env / shell : NOM_EN_MAJUSCULES=valeur, sans espace autour du « = ».
# Le nom peut être précédé d'un numéro de ligne (affichage de l'outil Read de
# Claude Code : « 3→NOM=… » ou « 3\tNOM=… »), d'où l'absence d'ancrage en début
# de ligne : on exige seulement qu'aucune lettre ne précède le nom.
_ENV_ASSIGNMENT = re.compile(
    r"(?P<prefix>(?<![A-Za-z0-9_])(?:export[ \t]+)?[A-Z0-9_]*(?:SECRET|TOKEN|"
    r"PASSWORD|PASSWD|PWD|API_?KEY|PRIVATE_?KEY|ACCESS_?KEY|CREDENTIAL|"
    r"MOT_?DE_?PASSE)[A-Z0-9_]*=)(?P<quote>[\"']?)(?P<value>[^\s\"'#]{4,})(?P=quote)"
)
# Code ou configuration : "api_key": "valeur", password = 'valeur', token: "valeur".
_QUOTED_ASSIGNMENT = re.compile(
    rf"(?i)(?P<prefix>[\"']?{_SENSITIVE_NAME}[\"']?[ \t]*[:=][ \t]*)"
    r"(?P<quote>[\"'])(?P<value>[^\"'\n]{6,})(?P=quote)"
)
# Adresse avec mot de passe : scheme://utilisateur:motdepasse@hote
_URL_PASSWORD = re.compile(
    r"(?P<prefix>\b[a-z][a-z0-9+.-]*://[^\s:/@]+:)(?P<value>[^\s@/]{3,})(?=@)"
)

_PLACEHOLDER = re.compile(
    r"(?i)^(?:x+|\*+|\.+|<[^>]*>|\$\{[^}]*\}|\$[A-Z_]+|your[_-].*|changeme|"
    r"change[_-]?me|example|exemple|placeholder|todo|none|null|true|false|"
    r"\[SECRET MASQUÉ.*)$"
)


@dataclass(slots=True)
class SecretScan:
    """Ce que le filtre a trouvé (par type, sans jamais conserver la valeur)."""

    found: dict[str, int] = field(default_factory=dict)

    def add(self, kind: str) -> None:
        self.found[kind] = self.found.get(kind, 0) + 1

    @property
    def total(self) -> int:
        return sum(self.found.values())

    def summary(self) -> str:
        return ", ".join(
            f"{kind} : {count}" for kind, count in sorted(self.found.items())
        )


class SecretFilter:
    """Masque les secrets d'un texte. Construit une fois par requête."""

    def __init__(
        self,
        config: SecretsConfig,
        known_secrets: Iterable[str] = (),
    ) -> None:
        self._formats = _KNOWN_FORMATS + tuple(
            ("motif_personnel", re.compile(pattern))
            for pattern in config.motifs_supplementaires
        )
        # Les plus longues d'abord, pour ne pas masquer à moitié une clé.
        self._known = tuple(
            sorted(
                {secret for secret in known_secrets if len(secret) >= 8},
                key=len,
                reverse=True,
            )
        )

    def mask_text(self, text: str, scan: SecretScan) -> str:
        for secret in self._known:
            if secret in text:
                scan.add("cle_configuree")
                text = text.replace(secret, MASK_TEMPLATE.format("cle_configuree"))
        for kind, pattern in self._formats:
            text = pattern.sub(_replacer(kind, scan), text)
        for kind, pattern in (
            ("valeur_sensible", _ENV_ASSIGNMENT),
            ("valeur_sensible", _QUOTED_ASSIGNMENT),
            ("mot_de_passe_url", _URL_PASSWORD),
        ):
            text = pattern.sub(_value_replacer(kind, scan), text)
        return text

    def mask_value(self, value: JsonValue, scan: SecretScan) -> JsonValue:
        """Parcourt une valeur JSON et masque toutes les chaînes de texte."""
        if isinstance(value, str):
            return self.mask_text(value, scan)
        if isinstance(value, dict):
            return {
                key: item if key in _SKIPPED_KEYS else self.mask_value(item, scan)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self.mask_value(item, scan) for item in value]
        return value


def _replacer(kind: str, scan: SecretScan) -> Callable[[re.Match[str]], str]:
    def replace(_match: re.Match[str]) -> str:
        scan.add(kind)
        return MASK_TEMPLATE.format(kind)

    return replace


def _value_replacer(kind: str, scan: SecretScan) -> Callable[[re.Match[str]], str]:
    def replace(match: re.Match[str]) -> str:
        value = match.group("value")
        if _PLACEHOLDER.match(value) or value.startswith("[SECRET"):
            return match.group(0)
        scan.add(kind)
        quote = match.groupdict().get("quote") or ""
        return f"{match.group('prefix')}{quote}{MASK_TEMPLATE.format(kind)}{quote}"

    return replace


def configured_secrets(settings: Settings) -> list[str]:
    """Toutes les clés et mots de passe déjà connus de FCC."""
    values: list[str] = []

    def collect(item: object) -> None:
        if isinstance(item, SecretStr):
            values.append(item.get_secret_value())
        elif isinstance(item, tuple):
            for entry in item:
                collect(entry)

    for name in type(settings).model_fields:
        item: object = getattr(settings, name)
        if isinstance(item, str) and ("token" in name or "password" in name):
            values.append(item)
        else:
            collect(item)
    for provider in settings.custom_providers:
        collect(provider.api_keys)
    return [value for value in values if value]


def filter_secrets(
    body: JsonObject,
    config: SecretsConfig,
    settings: Settings,
) -> SecretScan:
    """Masque (ou bloque) les secrets de ``body`` en place.

    Seuls ``system`` et ``messages`` sont examinés : c'est ce qui contient le
    texte de la conversation et le contenu des fichiers lus par les outils.
    """
    scan = SecretScan()
    if not config.actif:
        return scan
    secret_filter = SecretFilter(config, configured_secrets(settings))
    for key in ("system", "messages"):
        if key in body:
            body[key] = secret_filter.mask_value(body[key], scan)
    if scan.total and config.mode == "bloquer":
        raise InvalidRequestError(
            "FCC+ a bloqué l'envoi : la conversation contient un secret "
            f"({scan.summary()}). Retirez-le de la conversation, ou passez le "
            "filtre anti-secrets en mode « masquer » dans les réglages."
        )
    return scan
