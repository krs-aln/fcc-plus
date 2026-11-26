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

from .assistant.service import AssistantService
from .installation import load_state
from .keychain import MacKeychain
from .supervisor import Supervisor
from .web import create_app

DEFAULT_PORT = 8090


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
    supervisor = Supervisor(store, load_state, log_dir=paths.config_dir_path() / "logs")
    service = AssistantService(store, supervisor)
    app = create_app(service, supervisor, store)
    url = f"http://127.0.0.1:{args.port}/assistant"

    state = load_state()
    if state.assistant_termine and not args.assistant:
        logger.info("FCC+ : démarrage de FCC et de ses services")
        threading.Thread(target=supervisor.start_all, daemon=True).start()
    elif not args.sans_navigateur:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    logger.info("FCC+ : assistant sur {}", url)
    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        supervisor.stop_all()


if __name__ == "__main__":
    main()
