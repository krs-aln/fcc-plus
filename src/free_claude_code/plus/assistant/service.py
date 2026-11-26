"""Déroulé de l'assistant : 9 étapes, chacune validée par un vrai test.

Règles (cahier des charges, phase 2) :
- « Continuer » ne s'ouvre que si l'étape en cours est validée par un test réel ;
- une étape « Recommandé » ou « Facultatif » peut être passée : l'assistant dit
  alors ce qui ne marchera pas, et la garde pour plus tard (Réglages) ;
- à la réouverture, on reprend à la première étape non validée ;
- les clés vont dans le Trousseau, jamais dans un fichier.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from loguru import logger

from free_claude_code.core.json_types import JsonObject

from ..config import load_plus_config
from ..installation import (
    FREELLMAPI_APP_URL,
    FREELLMAPI_SERVICE_URL,
    InstallationState,
    load_state,
    save_state,
)
from ..keychain import (
    ALL_KEYS,
    FREELLMAPI_KEY,
    GEMINI_KEY,
    GROQ_KEY,
    NVIDIA_KEY,
    KeychainError,
    SecretStore,
)
from ..supervisor import Supervisor
from . import fcc_config, freellmapi, profiles, providers, tools
from .catalog import export_configuration
from .final_test import run_final_test
from .mac import check_mac
from .results import CheckLine, CheckResult

type Necessity = Literal["Obligatoire", "Recommandé", "Facultatif"]


@dataclass(frozen=True, slots=True)
class Step:
    id: str
    label: str
    necessity: Necessity
    tag: str
    skip_warning: str = ""


STEPS: tuple[Step, ...] = (
    Step("mac", "Vérification du Mac", "Obligatoire", "Obligatoire"),
    Step("outils", "Outils nécessaires", "Obligatoire", "Obligatoire"),
    Step("nvidia", "Clé NVIDIA", "Obligatoire", "Obligatoire"),
    Step("freellmapi", "FreeLLMAPI", "Obligatoire", "Obligatoire"),
    Step(
        "groq",
        "Clé Groq",
        "Recommandé",
        "Recommandé · vidéos",
        "Sans Groq, les vidéos sans sous-titres ne pourront pas être transcrites "
        "(seuls les sous-titres existants seront lus).",
    ),
    Step(
        "gemini",
        "Clé Gemini",
        "Recommandé",
        "Recommandé · vidéos",
        "Sans Gemini, pas d'analyse vidéo complète par Gemini, ni de secours Gemini.",
    ),
    Step(
        "autres",
        "Autres fournisseurs",
        "Facultatif",
        "Facultatif",
        "Aucun fournisseur en plus : NVIDIA et FreeLLMAPI suffisent pour commencer.",
    ),
    Step("profil", "Profil et projet", "Obligatoire", "Obligatoire"),
    Step("test_final", "Test final", "Obligatoire", "Obligatoire"),
)
STEP_IDS = tuple(step.id for step in STEPS)


@dataclass(slots=True)
class Job:
    """Travail long (installation de FreeLLMAPI), suivi par la page."""

    running: bool = False
    done: list[str] = field(default_factory=list)
    current: str = ""
    error: str = ""
    result: CheckResult | None = None


class AssistantError(RuntimeError):
    """Action refusée, avec un message en français pour la page."""


class AssistantService:
    def __init__(
        self,
        store: SecretStore,
        supervisor: Supervisor,
        *,
        state_loader: Callable[[], InstallationState] = load_state,
        state_saver: Callable[[InstallationState], None] = save_state,
    ) -> None:
        self._store = store
        self._supervisor = supervisor
        self._load = state_loader
        self._save = state_saver
        self._lock = threading.Lock()
        self.job = Job()
        self._installing: set[str] = set()
        self.last_results: dict[str, JsonObject] = {}

    # ------------------------------------------------------------------ état

    def current_step(self, state: InstallationState) -> str:
        return next(
            (
                step.id
                for step in STEPS
                if state.etapes.get(step.id) not in ("valide", "passe")
            ),
            STEPS[-1].id,
        )

    def overview(self) -> JsonObject:
        state = self._load()
        steps: list[JsonObject] = [
            {
                "id": step.id,
                "label": step.label,
                "necessity": step.necessity,
                "tag": step.tag,
                "status": state.etapes.get(step.id, "a_faire"),
                "skip_warning": step.skip_warning,
            }
            for step in STEPS
        ]
        return {
            "steps": steps,
            "current": self.current_step(state),
            "termine": state.assistant_termine,
            "alertes": list(state.alertes_catalogue),
            "infos": self._infos(state),
            "resultats": dict(self.last_results),
            "travail": {
                "en_cours": self.job.running,
                "fait": list(self.job.done),
                "actuel": self.job.current,
                "erreur": self.job.error,
            },
        }

    def _infos(self, state: InstallationState) -> JsonObject:
        return {
            "nvidia_existante": self._existing(NVIDIA_KEY),
            "groq_existante": self._existing(GROQ_KEY),
            "gemini_existante": self._existing(GEMINI_KEY),
            "freellmapi_app_installee": freellmapi.app_installed(),
            "freellmapi_app_active": freellmapi.app_running(),
            "freellmapi_cle_existante": bool(
                self._store.get(FREELLMAPI_KEY) or fcc_config.existing_freellmapi_key()
            ),
            "freellmapi_mode": state.freellmapi_mode,
            "profils": [
                {"id": p.id, "label": p.label, "description": p.description}
                for p in profiles.PROFILES.values()
            ],
            "profil": state.profil or "equilibre",
            "dossier_projet": state.dossier_projet
            or str(profiles.default_project_dir()),
            "autres": [
                {
                    "id": p.id,
                    "label": p.label,
                    "howto": p.howto,
                    "url": p.howto_url,
                    "enregistree": bool(self._store.get(p.env)),
                }
                for p in providers.OTHER_PROVIDERS
            ],
        }

    def _existing(self, name: str) -> str:
        """« trousseau », « fcc » (à migrer) ou « » (aucune)."""
        if self._store.get(name):
            return "trousseau"
        if fcc_config.existing_key(name):
            return "fcc"
        return ""

    def _mark(
        self, step_id: str, status: Literal["valide", "passe", "a_faire"]
    ) -> None:
        with self._lock:
            state = self._load()
            state.etapes[step_id] = status
            self._save(state)

    def _record(self, step_id: str, result: CheckResult) -> CheckResult:
        self.last_results[step_id] = result.to_json()
        self._mark(step_id, "valide" if result.ok else "a_faire")
        return result

    # ------------------------------------------------------------- actions

    def verify(self, step_id: str, payload: JsonObject) -> CheckResult:
        if step_id not in STEP_IDS:
            raise AssistantError(f"Étape inconnue : {step_id}")
        handler: Callable[[JsonObject], CheckResult] = getattr(
            self, f"_verify_{step_id}"
        )
        result = handler(payload)
        if step_id == "freellmapi" and self.job.running:
            return result
        return self._record(step_id, result)

    def skip(self, step_id: str) -> str:
        step = next((s for s in STEPS if s.id == step_id), None)
        if step is None or step.necessity == "Obligatoire":
            raise AssistantError(
                "Cette étape est obligatoire : elle ne peut pas être passée."
            )
        self._mark(step_id, "passe")
        return step.skip_warning

    def install_tool(self, tool_id: str) -> str:
        """Une seule installation à la fois par outil (plusieurs onglets, double clic)."""
        with self._lock:
            if tool_id in self._installing:
                raise AssistantError(
                    "Installation déjà en cours : attends qu'elle se termine."
                )
            self._installing.add(tool_id)
        try:
            return tools.install(tool_id)
        except tools.InstallError as error:
            raise AssistantError(str(error)) from error
        finally:
            with self._lock:
                self._installing.discard(tool_id)

    def export(self) -> str:
        return export_configuration(self._load(), self._store, ALL_KEYS)

    # ------------------------------------------------------ étape par étape

    def _verify_mac(self, _payload: JsonObject) -> CheckResult:
        return check_mac()

    def _verify_outils(self, _payload: JsonObject) -> CheckResult:
        return tools.check_tools()

    def _key_from(self, payload: JsonObject, name: str) -> tuple[str, bool]:
        """La clé saisie, ou celle déjà connue si la page demande de la réutiliser."""
        typed = payload.get("cle")
        if isinstance(typed, str) and typed.strip():
            return typed.strip(), False
        if payload.get("utiliser_existante"):
            stored = self._store.get(name)
            if stored:
                return stored, False
            legacy = fcc_config.existing_key(name)
            if legacy:
                return legacy, True
        return "", False

    def _save_key(self, name: str, value: str, *, from_fcc_file: bool) -> None:
        try:
            self._store.set(name, value)
        except KeychainError as error:
            raise AssistantError(str(error)) from error
        if from_fcc_file:
            fcc_config.remove_keys((name,))
            logger.info("FCC+ : clé {} déplacée de ~/.fcc/.env vers le Trousseau", name)
        self._restart_fcc_if_running()

    def _restart_fcc_if_running(self) -> None:
        if self._supervisor.fcc.running:
            threading.Thread(target=self._supervisor.restart_fcc, daemon=True).start()

    def _verify_nvidia(self, payload: JsonObject) -> CheckResult:
        key, legacy = self._key_from(payload, NVIDIA_KEY)
        if not key:
            return CheckResult(
                False, "Colle ta clé NVIDIA (elle commence par « nvapi- »)."
            )
        result = providers.check_nvidia(key)
        if result.ok:
            self._save_key(NVIDIA_KEY, key, from_fcc_file=legacy)
            return CheckResult(
                True,
                result.message + " Elle est rangée dans le Trousseau.",
                result.lines,
            )
        return result

    def _verify_groq(self, payload: JsonObject) -> CheckResult:
        return self._verify_simple_key(providers.GROQ, GROQ_KEY, payload)

    def _verify_gemini(self, payload: JsonObject) -> CheckResult:
        return self._verify_simple_key(providers.GEMINI, GEMINI_KEY, payload)

    def _verify_simple_key(
        self, provider: providers.KeyProvider, name: str, payload: JsonObject
    ) -> CheckResult:
        key, legacy = self._key_from(payload, name)
        result = providers.check_key(provider, key)
        if result.ok:
            self._save_key(name, key, from_fcc_file=legacy)
        return result

    def _verify_autres(self, payload: JsonObject) -> CheckResult:
        provider_id = payload.get("fournisseur")
        if isinstance(provider_id, str) and provider_id:
            provider = providers.KEY_PROVIDERS.get(provider_id)
            if provider is None or provider not in providers.OTHER_PROVIDERS:
                raise AssistantError("Fournisseur inconnu.")
            result = self._verify_simple_key(provider, provider.env, payload)
            if not result.ok:
                # Une clé refusée n'invalide pas l'étape (facultative).
                self.last_results["autres"] = result.to_json()
                state = self._load()
                return CheckResult(
                    state.etapes.get("autres") == "valide", result.message
                )
            return result
        saved = [p.label for p in providers.OTHER_PROVIDERS if self._store.get(p.env)]
        if saved:
            return CheckResult(
                True, "Fournisseurs enregistrés : " + ", ".join(saved) + "."
            )
        return CheckResult(
            False, "Ajoute une clé, ou clique sur « Passer cette étape »."
        )

    def _verify_freellmapi(self, payload: JsonObject) -> CheckResult:
        mode = payload.get("mode")
        if mode == "app":
            key = payload.get("cle")
            key = key.strip() if isinstance(key, str) else ""
            if not key and payload.get("utiliser_existante"):
                key = (
                    self._store.get(FREELLMAPI_KEY)
                    or fcc_config.existing_freellmapi_key()
                    or ""
                )
            if not key:
                return CheckResult(
                    False, "Colle la clé unique de ton app (« freellmapi-… »)."
                )
            result = freellmapi.check_endpoint(FREELLMAPI_APP_URL, key)
            if result.ok:
                self._connect_freellmapi("app", FREELLMAPI_APP_URL, key)
            return result
        if mode == "service":
            if self.job.running:
                return CheckResult(False, "Installation déjà en cours…")
            self.job = Job(running=True, current="Téléchargement de FreeLLMAPI")
            threading.Thread(target=self._install_service_job, daemon=True).start()
            return CheckResult(
                False, "Installation lancée : suis la progression ci-dessous."
            )
        raise AssistantError("Choisis ton app FreeLLMAPI ou le service léger.")

    def _connect_freellmapi(
        self, mode: Literal["app", "service"], url: str, key: str
    ) -> None:
        try:
            self._store.set(FREELLMAPI_KEY, key)
        except KeychainError as error:
            raise AssistantError(str(error)) from error
        fcc_config.upsert_freellmapi_provider(url)
        with self._lock:
            state = self._load()
            state.freellmapi_mode = mode
            state.freellmapi_url = url
            if mode == "service":
                state.freellmapi_dossier = str(freellmapi.service_dir())
            self._save(state)
        self._restart_fcc_if_running()

    def _install_service_job(self) -> None:
        job = self.job
        try:
            job.done = freellmapi.install_service()
            job.current = "Démarrage du service et création de sa clé de chiffrement"
            with self._lock:
                state = self._load()
                state.freellmapi_dossier = str(freellmapi.service_dir())
                state.freellmapi_mode = "service"
                self._save(state)
            if not self._supervisor.restart_freellmapi():
                raise RuntimeError(
                    "Le service FreeLLMAPI ne démarre pas (voir ~/.fcc/logs/freellmapi.log)."
                )
            if freellmapi.encryption_key_created():
                job.done.append("Clé de chiffrement créée")
            key = freellmapi.read_unified_key()
            if not key:
                raise RuntimeError("Clé unique introuvable dans la base de FreeLLMAPI.")
            job.current = "Test du service"
            result = freellmapi.check_endpoint(FREELLMAPI_SERVICE_URL, key)
            if result.ok:
                self._connect_freellmapi("service", FREELLMAPI_SERVICE_URL, key)
                job.done.append("Service démarré et testé")
            job.result = result
            self._record("freellmapi", result)
        except (RuntimeError, OSError, AssistantError) as error:
            job.error = str(error)
            self._record(
                "freellmapi", CheckResult(False, f"Installation impossible : {error}")
            )
        finally:
            job.current = ""
            job.running = False

    def _verify_profil(self, payload: JsonObject) -> CheckResult:
        profile_id = payload.get("profil")
        if not isinstance(profile_id, str) or profile_id not in profiles.PROFILES:
            return CheckResult(False, "Choisis un profil.")
        folder = payload.get("dossier")
        result = profiles.check_project_dir(
            folder if isinstance(folder, str) else "", create=bool(payload.get("creer"))
        )
        if not result.ok:
            return result
        path = profiles.apply_profile(profile_id)
        with self._lock:
            state = self._load()
            state.profil = profile_id
            state.dossier_projet = result.lines[0].detail if result.lines else ""
            self._save(state)
        label = profiles.PROFILES[profile_id].label
        return CheckResult(
            True,
            f"Profil « {label} » enregistré dans {path}. {result.message}",
            result.lines,
        )

    def _verify_test_final(self, _payload: JsonObject) -> CheckResult:
        if load_plus_config() is None:
            return CheckResult(
                False, "Le profil n'est pas encore enregistré (étape 8)."
            )
        fcc = self._supervisor.fcc
        if fcc.running:
            healthy = self._supervisor.restart_fcc()
        elif fcc.external:
            return CheckResult(
                False,
                "Un FCC lancé en dehors de FCC+ occupe le port 8082. Quitte-le "
                "(icône FCC de la barre de menus → Quitter), puis réessaie.",
            )
        else:
            healthy = self._supervisor.start_all()
        if not healthy:
            return CheckResult(
                False,
                "FCC ne démarre pas : voir ~/.fcc/logs/fcc.log.",
                (CheckLine("FCC", False, "ne répond pas"),),
            )
        token = fcc_config.proxy_token()
        if not token:
            return CheckResult(
                False, "Jeton du proxy FCC introuvable dans ~/.fcc/.env."
            )
        return run_final_test(
            fcc_url="http://127.0.0.1:8082",
            token=token,
            groq_key=self._store.get(GROQ_KEY),
            gemini_key=self._store.get(GEMINI_KEY),
        )
