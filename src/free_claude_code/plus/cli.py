"""Commande ``fccplus`` : lance FCC+ (assistant, puis FCC et FreeLLMAPI).

- Assistant pas encore terminé : ouvre l'assistant d'installation dans le
  navigateur.
- Assistant terminé : démarre FreeLLMAPI (service léger, si choisi) et FCC,
  avec les clés du Trousseau.
Ctrl+C arrête proprement tout ce que FCC+ a démarré.
"""

import argparse
import threading
import webbrowser

import uvicorn
from loguru import logger

from free_claude_code.config import paths

from . import video
from .app.events import EventBus
from .app.sessions import SessionManager
from .app.team import TeamSetup, team_setup
from .assistant import fcc_config, tools
from .assistant.service import AssistantService
from .config import load_plus_config
from .installation import load_state
from .keychain import MacKeychain
from .supervisor import Supervisor
from .web import create_app

DEFAULT_PORT = 8090
FCC_PORT = 8082


def team_for_project(project: str) -> TeamSetup | None:
    """L'équipe d'agents, si elle est activée dans les réglages et que le projet utilise Git."""
    if not load_state().equipe_active:
        return None
    config = load_plus_config()
    return team_setup(project, config.file_attente.max_simultanees if config else 3)


def claude_environment() -> dict[str, str]:
    """Claude Code (lancé par l'interface) passe par FCC+, avec le jeton du proxy."""
    return {
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{FCC_PORT}",
        "ANTHROPIC_AUTH_TOKEN": fcc_config.proxy_token() or "",
        "ANTHROPIC_API_KEY": "",
        "PATH": video.session_path(tools.search_path()),
    }


class Options(argparse.Namespace):
    port: int = DEFAULT_PORT
    sans_navigateur: bool = False
    assistant: bool = False


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="fccplus", description="Lance FCC+.")
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="port de la page FCC+"
    )
    parser.add_argument(
        "--sans-navigateur", action="store_true", help="ne pas ouvrir le navigateur"
    )
    parser.add_argument(
        "--assistant",
        action="store_true",
        help="rouvrir l'assistant même s'il est terminé",
    )
    args = parser.parse_args(argv, namespace=Options())

    store = MacKeychain()
    try:
        video.prepare(load_state(), store)
    except OSError as error:
        logger.warning("FCC+ : analyse vidéo non préparée ({})", error)
    supervisor = Supervisor(store, load_state, log_dir=paths.config_dir_path() / "logs")
    service = AssistantService(store, supervisor)
    bus = EventBus()
    manager = SessionManager(bus, claude_environment, team_provider=team_for_project)
    app = create_app(service, supervisor, store, manager=manager, bus=bus)
    state = load_state()
    page = "assistant" if args.assistant or not state.assistant_termine else "app"
    url = f"http://127.0.0.1:{args.port}/{page}"

    if state.assistant_termine and not args.assistant:
        logger.info("FCC+ : démarrage de FCC et de ses services")
        threading.Thread(target=supervisor.start_all, daemon=True).start()
    if not args.sans_navigateur:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    logger.info(
        "FCC+ : {} sur {}", "assistant" if page == "assistant" else "application", url
    )
    try:
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=args.port,
            log_level="warning",
            # Les connexions en direct (onglets ouverts) ne doivent pas bloquer
            # l'arrêt : 3 secondes au plus, puis on ferme.
            timeout_graceful_shutdown=3,
        )
    finally:
        supervisor.stop_all()


if __name__ == "__main__":
    main()
