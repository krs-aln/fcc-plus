"""Protections communes du serveur FCC+ : accès local uniquement.

- Adresse du client ET en-tête Host doivent être locaux (pas d'accès depuis
  le réseau, pas de « DNS rebinding »).
- Les actions portent l'en-tête ``X-FCCPlus`` (une page d'un autre site ne
  peut pas l'ajouter sans autorisation du navigateur).
- La connexion en direct (WebSocket) vérifie aussi l'origine de la page.
"""

import ipaddress

from fastapi import HTTPException, Request, WebSocket

ACTION_HEADER = "x-fccplus"


def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    host = host.strip("[]").split("%")[0]
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host_name(header: str) -> str:
    if header.startswith("["):
        return header[1:].split("]", 1)[0]
    return header.rsplit(":", 1)[0]


def require_local(request: Request) -> None:
    client = request.client.host if request.client else None
    if not is_loopback(client) or not is_loopback(
        _host_name(request.headers.get("host", ""))
    ):
        raise HTTPException(
            status_code=403, detail="FCC+ n'est accessible que depuis ce Mac."
        )


def require_action(request: Request) -> None:
    require_local(request)
    if request.headers.get(ACTION_HEADER) != "1":
        raise HTTPException(
            status_code=403, detail="Action refusée (en-tête manquant)."
        )


def websocket_allowed(websocket: WebSocket) -> bool:
    """Connexion en direct : client local, Host local, et page servie par FCC+."""
    client = websocket.client.host if websocket.client else None
    host = websocket.headers.get("host", "")
    origin = websocket.headers.get("origin", "")
    if not is_loopback(client) or not is_loopback(_host_name(host)):
        return False
    return origin in (f"http://{host}", f"https://{host}")
