"""File d'attente avec priorités : l'agent principal passe avant les sous-agents."""

import asyncio

import pytest

from free_claude_code.plus.priority import PriorityGate


@pytest.mark.asyncio
async def test_capacity_is_respected_and_priority_order_used() -> None:
    gate = PriorityGate(1)
    first = await gate.acquire(0)
    order: list[str] = []

    async def worker(name: str, priority: int) -> None:
        release = await gate.acquire(priority)
        order.append(name)
        await release()

    tasks = [
        asyncio.create_task(worker("sous-agent-1", 2)),
        asyncio.create_task(worker("sous-agent-2", 2)),
    ]
    await asyncio.sleep(0)
    tasks.append(asyncio.create_task(worker("principal", 0)))
    await asyncio.sleep(0)
    assert gate.active == 1 and gate.waiting == 3
    await first()
    await asyncio.gather(*tasks)
    assert order == ["principal", "sous-agent-1", "sous-agent-2"]
    assert gate.active == 0


@pytest.mark.asyncio
async def test_three_agents_never_exceed_capacity() -> None:
    gate = PriorityGate(2)
    running = 0
    peak = 0

    async def agent(priority: int) -> None:
        nonlocal running, peak
        release = await gate.acquire(priority)
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        await release()

    await asyncio.gather(*(agent(p) for p in (0, 2, 2, 1, 2)))
    assert peak == 2


@pytest.mark.asyncio
async def test_cancelled_waiter_does_not_leak_a_slot() -> None:
    gate = PriorityGate(1)
    release = await gate.acquire(0)
    waiter = asyncio.create_task(gate.acquire(1))
    await asyncio.sleep(0)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    await release()
    assert gate.active == 0
    again = await asyncio.wait_for(gate.acquire(0), 1)
    await again()
    await again()  # une deuxième libération ne compte pas
    assert gate.active == 0
