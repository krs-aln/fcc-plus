"""File d'attente partagée avec priorités.

FCC limite déjà le débit par fournisseur (requêtes par fenêtre de temps,
requêtes simultanées, pause après une erreur 429). FCC+ ajoute devant une
file commune à tous les agents : quand trop de requêtes arrivent en même
temps, l'agent principal passe avant les sous-agents, et à priorité égale
c'est le premier arrivé qui passe.
"""

import asyncio
import heapq
import itertools
import weakref
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

type Release = Callable[[], Awaitable[None]]


@dataclass(order=True, slots=True)
class _Waiter:
    priority: int
    order: int
    future: asyncio.Future[None] = field(compare=False)


class PriorityGate:
    """Laisse passer au plus ``capacity`` requêtes, par ordre de priorité."""

    def __init__(self, capacity: int) -> None:
        self._capacity = capacity
        self._active = 0
        self._waiters: list[_Waiter] = []
        self._counter = itertools.count()

    @property
    def active(self) -> int:
        return self._active

    @property
    def waiting(self) -> int:
        return sum(1 for waiter in self._waiters if not waiter.future.done())

    def resize(self, capacity: int) -> None:
        self._capacity = capacity
        self._wake()

    async def acquire(self, priority: int) -> Release:
        """Attend son tour ; renvoie la fonction à appeler une fois la réponse finie."""
        if self._active < self._capacity and not self.waiting:
            self._active += 1
            return self._release_once()
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        heapq.heappush(self._waiters, _Waiter(priority, next(self._counter), future))
        try:
            await future
        except asyncio.CancelledError:
            if future.done() and not future.cancelled():
                # La place venait d'être attribuée : on la rend.
                self._active -= 1
                self._wake()
            raise
        return self._release_once()

    def _release_once(self) -> Release:
        released = False

        async def release() -> None:
            nonlocal released
            if released:
                return
            released = True
            self._active -= 1
            self._wake()

        return release

    def _wake(self) -> None:
        while self._waiters and self._active < self._capacity:
            waiter = heapq.heappop(self._waiters)
            if waiter.future.done():
                continue
            self._active += 1
            waiter.future.set_result(None)


_gates: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, PriorityGate] = (
    weakref.WeakKeyDictionary()
)


def shared_gate(capacity: int) -> PriorityGate:
    """La file commune du serveur (une par boucle d'événements)."""
    loop = asyncio.get_running_loop()
    gate = _gates.get(loop)
    if gate is None:
        gate = PriorityGate(capacity)
        _gates[loop] = gate
    else:
        gate.resize(capacity)
    return gate
